"""The recorded orchestra, with a pretend sampler that plays one tone as long as it is asked to."""
import json
import sys
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from scipy.io import wavfile

from suzu_transcribe_engine.orchestra import lacking
from suzu_transcribe_engine.orchestra.mix import FOLDER, Orchestra, instruments, play
from suzu_transcribe_engine.orchestra.player import LEAD, TAIL, Run
from suzu_transcribe_engine.orchestra.sampler import _wider, number

SAMPLER = f"""#!{sys.executable}
import sys
import numpy as np
from scipy.io import wavfile
given = dict(zip(sys.argv[1::2], sys.argv[2::2]))
time = np.arange(round(44100 * SECONDS)) / 44100
wavfile.write(given["--wav"], 44100, (np.sin(2765 * time)[:, None] * [9000, 9000]).astype(np.int16))
"""


def note(step, octave, duration=2, marks="", slur="", chord=False, grace=False):
    notations = (f"<articulations><{marks}/></articulations>" if marks in ("staccato", "accent")
                 else f"<ornaments><{marks}/></ornaments>" if marks == "trill-mark" else f"<{marks}/>" if marks else "")
    slur = f'<slur type="{slur}" number="1"/>' if slur else ""
    return (f"<note>{'<grace/>' if grace else ''}{'<chord/>' if chord else ''}<pitch><step>{step}</step><octave>{octave}"
            f"</octave></pitch>{'' if grace else f'<duration>{duration}</duration>'}<voice>1</voice>"
            f"<notations>{notations}{slur}</notations></note>")


def score(tmp_path, notes, instrument="Flute", more=""):
    """One bar of 4/4 at 120, so two seconds; a quarter note has the duration 2."""
    path = tmp_path / "score.musicxml"
    path.write_text(f"""<score-partwise><part-list><score-part id="P1"><part-name>{instrument}</part-name>
        <score-instrument id="P1-I1"><instrument-name>{instrument}</instrument-name></score-instrument></score-part></part-list>
        <part id="P1"><measure number="1"><attributes><divisions>2</divisions></attributes>
        <direction><sound tempo="120"/></direction>{more}{notes}</measure></part></score-partwise>""")
    return path


def runs(tmp_path, notes, instrument="Flute"):
    player, = [player for _, player in Orchestra(score(tmp_path, notes, instrument), tmp_path, tmp_path, tmp_path).players]
    return player, {run.role: run for run in player.plan()}


def test_each_mark_gets_its_recording(tmp_path):
    _, found = runs(tmp_path, note("C", 5, marks="staccato") + note("D", 5, marks="accent") + note("E", 5, slur="start")
                    + note("F", 5, slur="stop"))
    assert {role: [key for _, _, key, _ in run.notes] for role, run in found.items()} == {
        "staccato": [72], "accent": [74], "legato": [76, 77]}
    first, second = found["legato"].notes
    assert first[1] > second[0], "slurred notes overlap, so the sampler slides"
    assert runs(tmp_path, note("C", 5, marks="staccato"), "Harp")[1].keys() == {"hit"}


def test_graces_come_before_the_beat_and_a_trill_goes_up_and_down(tmp_path):
    _, found = runs(tmp_path, note("C", 5) + note("B", 5, grace=True) + note("A", 5, 4, "trill-mark"))
    grace, *trill = [(start - LEAD, key) for start, _, key, _ in found["legato"].notes]
    assert grace[1] == 83 and 0.3 < grace[0] < 0.5 and {key for _, key in trill} == {81, 83} and len(trill) > 8


@pytest.mark.parametrize("instrument", ["Snare Drum", "Cymbals", "Timpani"])
def test_a_drum_with_a_trill_rolls(tmp_path, instrument):
    written = note("C", 3, 8, "trill-mark")
    if instrument != "Timpani":
        written = written.replace("pitch>", "unpitched>").replace("step>", "display-step>").replace("octave>", "display-octave>")
    assert runs(tmp_path, written, instrument)[1].keys() <= {"roll", "hit"}


def test_every_recording_of_an_instrument_has_its_measured_levels():
    known, levels = instruments(), json.loads((FOLDER / "levels.json").read_text())["patches"]
    assert {name: info["patches"].keys() | ({"roll"} if "roll_key" in info else set()) for name, info in known.items()} == {
        name: roles.keys() for name, roles in levels.items()}


def test_silence_is_left_out_and_comes_back_at_its_place(tmp_path):
    player, _ = runs(tmp_path, note("C", 5))
    player.seconds = 100
    run = Run("sustain", [(2.0, 3.0, 72, 100), (2.5, 4.0, 74, 100), (50.0, 51.0, 76, 100)])
    stretches = player.stretches(run)
    assert stretches == [(1700, 8000), (49700, 55000)]
    assert [(round(start, 3), key) for start, _, key, _ in player.close_together(run, stretches)] == [
        (0.3, 72), (0.8, 74), (6.6, 76)]


def test_the_sound_is_as_long_as_that_of_musescore(tmp_path):
    samples, sampler = tmp_path / "samples", tmp_path / "sfizz_render"
    for patch in instruments()["Flute"]["patches"].values():
        (samples / patch).parent.mkdir(parents=True, exist_ok=True)
        (samples / patch).write_text("<region> sample=a.wav lokey=c4 hikey=c5")
    sampler.write_text(SAMPLER.replace("SECONDS", "8"))
    sampler.chmod(0o755)
    play(score(tmp_path, note("C", 5) + note("D", 5, 6)), tmp_path / "sound.wav", samples, sampler, "/nowhere", 5)
    rate, sound = wavfile.read(tmp_path / "sound.wav")
    assert len(sound) == round((2 + TAIL) * rate) and np.abs(sound).max() > 0.001


def test_the_outermost_recordings_serve_the_keys_beyond():
    assert _wider("lokey=c4 hikey=e4 lokey=f4 hikey=c5", "lokey", min, -24) == "lokey=36 hikey=e4 lokey=f4 hikey=c5"
    assert (number("c4"), number("f#3"), number("61")) == (60, 54, 61)


def test_musescore_gets_only_the_parts_that_the_orchestra_lacks(tmp_path):
    path = score(tmp_path, note("C", 3, 8), "Bass Guitar")
    orchestra = Orchestra(path, tmp_path, tmp_path, tmp_path)
    assert not orchestra.players and [part.name for part in orchestra.lacking] == ["Bass Guitar"]
    assert len(lacking.only_these(ET.parse(path), orchestra.lacking).getroot().findall("part")) == 1
