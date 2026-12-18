"""Makes the sound of a finished score: the MP3 file, and if asked the WAV file before it.

The recorded orchestra (orchestra/) plays the score; instruments that it lacks (guitars, drum set ...) MuseScore plays.
The MP3's loudest moment is at about -1 dB. This is the same path as on the transcription site.
"""
import contextlib
import math
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path

from . import settings
from .playback import LONGEST_RUN_SECONDS, end_group, export

LONGEST_FFMPEG_SECONDS = 600
SCREEN_STARTS_WITHIN_SECONDS = 30

# the licence of the recordings asks for it; it goes into the MP3 file
CREDIT = ("Uses samples of Sonatina Symphonic Orchestra by Mattias Westlund and others (organ: Nicholas Appleton), "
          "CC Sampling Plus 1.0, https://creativecommons.org/licenses/sampling+/1.0/")


class NoScreen(RuntimeError):
    pass


def make_sound(score: Path, mp3: Path, musescore: str, samples: Path | None, sfizz: Path | None,
               wav: Path | None = None, musescore_only: bool = False) -> str:
    """Writes mp3 (and wav, the sound before its loudness is set). Tells who played it: "orchestra" or "musescore".
    musescore_only: MuseScore's own sounds play everything, as on the site when the orchestra fails.
    Raises ValueError for a file that is not a MusicXML score, RuntimeError when a program fails."""
    try:
        tree = ET.parse(score)
    except (OSError, ET.ParseError) as error:
        raise ValueError(f"{score}: {error}") from error
    if tree.getroot().tag != "score-partwise":
        raise ValueError(f"{score}: not a MusicXML score (score-partwise)")
    mp3.parent.mkdir(parents=True, exist_ok=True)
    player = "musescore" if musescore_only else "orchestra"
    with tempfile.TemporaryDirectory(dir=mp3.parent, prefix="render-") as folder:
        played, plain = Path(folder) / "played.musicxml", Path(folder) / "plain.wav"
        _without_fermatas(tree).write(played, encoding="UTF-8", xml_declaration=True)
        with screen() as environment:
            if musescore_only:
                export(musescore, played, plain, LONGEST_RUN_SECONDS, **environment)
            else:
                _by_orchestra(played, plain, musescore, samples, sfizz, environment)
        if wav:
            wav.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(plain, wav)
        _encode(plain, Path(folder) / "sound.mp3", settings.config()["render"],
                CREDIT if player == "orchestra" else "")
        (Path(folder) / "sound.mp3").replace(mp3)
    return player


def _by_orchestra(source: Path, plain: Path, musescore: str, samples: Path, sfizz: Path, environment: dict) -> None:
    """In a program of its own, so that a crash or too little memory cannot end this one."""
    with tempfile.TemporaryFile() as told:
        program = subprocess.Popen(
            [sys.executable, "-m", "suzu_transcribe_engine.orchestra", "--score", source, "--wav", plain,
             "--samples", samples, "--sfizz", sfizz, "--musescore", musescore, "--longest", str(LONGEST_RUN_SECONDS)],
            stdin=subprocess.DEVNULL, stdout=told, stderr=told, start_new_session=True,
            env={**os.environ, **environment})
        try:
            code = program.wait()
        finally:
            end_group(program)
        if code or not plain.exists():
            told.seek(0)
            raise RuntimeError(f"the orchestra did not play (code {code}): {told.read().decode(errors='replace')[-600:]}")


def _without_fermatas(tree: ET.ElementTree) -> ET.ElementTree:
    """The bar map already holds the real lengths, so a fermata must not add to them."""
    for parent in list(tree.iter()):
        for fermata in parent.findall("fermata"):
            parent.remove(fermata)
    return tree


# --- the loudness ----------------------------------------------------------------------------------------------------

def _encode(plain: Path, target: Path, wanted: dict, comment: str) -> None:
    """MP3 moves the peaks a little, so the finished file is measured, and made again if it is too far off."""
    peak = _peak_db(plain)
    gain = 0.0 if math.isinf(peak) else wanted["mp3_peak_db"] - peak  # inf: a score of rests only
    for _ in range(2):
        _ffmpeg("-i", str(plain), "-map_metadata", "-1", "-metadata", f"comment={comment}", "-af", f"volume={gain:.2f}dB:precision=double",
                "-c:a", "libmp3lame", "-b:a", f"{wanted['mp3_kbit_per_second']}k", str(target))
        off = _peak_db(target) - wanted["mp3_peak_db"]
        if math.isinf(off) or abs(off) <= wanted["mp3_peak_may_be_off_db"]:
            break
        gain -= off


def _peak_db(sound: Path) -> float:
    """Measured on numbers with a decimal point, where a peak can be above 0 dB and is not cut off."""
    told = _ffmpeg("-i", str(sound), "-af", "aformat=sample_fmts=flt,astats=measure_perchannel=none", "-f", "null", "-")
    return float(re.search(r"Peak level dB: (\S+)", told)[1])


def _ffmpeg(*arguments: str) -> str:
    run = subprocess.run(["ffmpeg", "-y", "-nostdin", "-hide_banner", *arguments], capture_output=True, text=True,
                         timeout=LONGEST_FFMPEG_SECONDS, check=False)
    if run.returncode:
        raise RuntimeError(f"ffmpeg: {run.stderr[-600:]}")
    return run.stderr


# --- the screen ------------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def screen() -> Iterator[dict[str, str]]:
    """MuseScore wants a screen. A Linux computer without one gets a pretend screen, Xvfb, for as long as it works."""
    if sys.platform != "linux" or os.environ.get("DISPLAY"):
        yield {}
        return
    told, tells = os.pipe()
    try:
        try:
            program = subprocess.Popen(
                ["Xvfb", "-displayfd", str(tells), "-screen", "0", "1280x1024x24", "-nolisten", "tcp"],
                pass_fds=(tells,), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
        except OSError as error:
            raise NoScreen(f"Xvfb did not start: {error}") from error
        finally:
            os.close(tells)
        try:
            is_ready = select.select([told], [], [], SCREEN_STARTS_WITHIN_SECONDS)[0]
            number = os.read(told, 20).decode().strip() if is_ready else ""  # it picks a free one and tells it
            if not number:
                raise NoScreen("Xvfb did not start")
            yield {"DISPLAY": f":{number}"}
        finally:
            end_group(program)
    finally:
        os.close(told)
