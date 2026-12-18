"""Playing by rules: nothing changes at strength 0, the bars stay where they are, and no note gets lost."""
import copy

import numpy as np
import pytest

from suzu_transcribe_engine import settings
from suzu_transcribe_engine.orchestra import human
from suzu_transcribe_engine.orchestra.mix import Orchestra, instruments
from suzu_transcribe_engine.orchestra.notes import Score
from tests.test_orchestra import note, score

LINE = note("C", 5) + note("E", 5) + note("G", 5) + note("D", 5)
TWO_BARS = LINE + "</measure><measure number='2'>" + LINE


def rules(**strengths) -> dict:
    found = copy.deepcopy(settings.config()["render"]["orchestra"]["human"])
    found["strengths"] = {**dict.fromkeys(found["strengths"], 0), **strengths}
    return found


def keys_down(path, tmp_path, given) -> list:
    orchestra = Orchestra(path, tmp_path, tmp_path, tmp_path, given)
    return [(run.role, run.notes, run.offsets, player.controls(np.arange(5000) / 1000))
            for _, player in orchestra.players for run in player.plan()]


def test_at_strength_0_nothing_changes(tmp_path):
    path = score(tmp_path, TWO_BARS, "Violin I")
    plain, asked = Score(path), Score(path)
    human.perform(asked, rules())
    assert [vars(part) | {"notes": [vars(each) for each in part.notes]} for part in plain.parts] == [
        vars(part) | {"notes": [vars(each) for each in part.notes]} for part in asked.parts]


@pytest.mark.parametrize("strength", ["phrases", "melody_lead"])
def test_bars_stay_where_they_are(tmp_path, strength):
    path = score(tmp_path, TWO_BARS)
    plain, moved = Score(path), Score(path)
    human.perform(moved, rules(**{strength: 1}))
    assert moved.bars == [0, 4] and moved.seconds == plain.seconds
    assert [moved.clock(bar) for bar in moved.bars] == [plain.clock(bar) for bar in plain.bars]
    for before, after in zip(plain.parts[0].notes, moved.parts[0].notes):
        if before.start in plain.bars:
            assert abs(after.at - before.at) <= 0.0101


def test_a_soloist_plays_the_highest_held_notes(tmp_path):
    path = score(tmp_path, note("C", 5) + note("E", 5, chord=True) + note("G", 5, marks="staccato"), "Violin I")
    players = Orchestra(path, tmp_path, tmp_path, tmp_path, rules(solo_strings=1)).players
    assert [[each.key for each in player.part.notes] for _, player in players] == [[72, 76, 79], [76]]


def test_every_step_is_on_and_no_note_is_lost(tmp_path):
    """All three are on, as on the site."""
    assert settings.config()["render"]["orchestra"]["human"]["strengths"] == {
        "phrases": 1, "solo_strings": 1, "melody_lead": 1}
    path = score(tmp_path, TWO_BARS, "Violin I")
    plain, usual = keys_down(path, tmp_path, rules()), keys_down(path, tmp_path, None)
    section, soloist = usual[:len(plain)], usual[len(plain):]
    assert usual != plain and soloist
    for runs in (section, soloist):
        assert sorted(key for _, notes, *_ in runs for _, _, key, _ in notes) == sorted(
            key for _, notes, *_ in plain for _, _, key, _ in notes)
        assert all(end > start for _, notes, *_ in runs for start, end, *_ in notes)


def test_the_soloists_need_only_held_recordings():
    """So the copy for the site leaves their short and plucked ones out (tools.used_files)."""
    solos = {name: set(info["solo"]["patches"]) for name, info in instruments().items() if "solo" in info}
    assert list(solos) == ["Violin I", "Violin II", "Viola", "Violoncello", "Double Bass"]
    assert all(roles == {"sustain", "legato", "accent"} for roles in solos.values())
