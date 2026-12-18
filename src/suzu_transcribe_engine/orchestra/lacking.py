"""The instruments that the recorded orchestra does not have (guitars, drum set ...): MuseScore plays them, all in one
go, and they are set to the same loudness as the others."""
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from ..playback import export
from .loudness import RATE, decibels, powers, smooth, weighted
from .notes import Part, Score
from .player import NOTE_LEVEL_AT_MF

SEAT, LEVEL_DB, DB_PER_DYNAMIC = [0, 5], -3, 4
LISTENED_SECONDS, MOST_MOMENTS = 0.3, 400  # from the start of a note; more notes are not needed to know the level


def only_these(tree: ET.ElementTree, parts: list[Part]) -> ET.ElementTree:
    """The score with these parts alone, in the tempo of the whole, which stands in its first part."""
    root, wanted = tree.getroot(), {part.id for part in parts}
    elements = root.findall("part")
    tempos = [[direction for direction in measure.findall("direction") if direction.find("sound[@tempo]") is not None]
              for measure in elements[0].findall("measure")]
    kept = [element for element in elements if element.get("id") in wanted]
    if kept[0] is not elements[0]:
        for found, measure in zip(tempos, kept[0].findall("measure")):
            place = 1 if len(measure) and measure[0].tag == "attributes" else 0
            for direction in reversed(found):
                measure.insert(place, direction)
    for element in elements:
        if element not in kept:
            root.remove(element)
    listed = root.find("part-list")
    for entry in list(listed):
        if entry.get("id") not in wanted:  # also the brackets
            listed.remove(entry)
    return tree


def play(score_path: Path, score: Score, parts: list[Part], musescore: str, longest_seconds: float,
         work: Path) -> tuple[Path, float]:
    """The sound, which starts with the first bar, and the dB it needs. Needs a screen, as every MuseScore."""
    alone, wav = work / "lacking.musicxml", work / "lacking.wav"
    only_these(ET.parse(score_path), parts).write(alone, encoding="UTF-8", xml_declaration=True)
    export(musescore, alone, wav, longest_seconds)
    rate, sound = wavfile.read(wav, mmap=True)
    if rate != RATE:
        raise RuntimeError(f"MuseScore made {rate} samples a second, not {RATE}")
    return wav, NOTE_LEVEL_AT_MF + LEVEL_DB - _level(sound, score, parts)


def _level(sound: np.ndarray, score: Score, parts: list[Part]) -> float:
    """How loud a single note at mf is. Where several parts start together, they share what is heard."""
    length = round(LISTENED_SECONDS * 1000)
    moments: dict[float, dict[str, float]] = {}  # seconds: the dynamic of each part that has a note there
    for part in parts:
        places, dynamics = zip(*part.curve)
        for note in part.notes:
            moments.setdefault(round(note.at, 2), {})[part.id] = float(np.interp(note.start, places, dynamics))
    found = []
    for at in sorted(moments)[::len(moments) // MOST_MOMENTS + 1]:
        piece = sound[round(at * RATE):][:round((LISTENED_SECONDS + 0.1) * RATE)]
        if len(piece) < LISTENED_SECONDS * RATE:
            continue
        loudest = decibels(smooth(powers(weighted(piece)), length)[:length].max())
        dynamics = list(moments[at].values())
        found.append(float(loudest) - DB_PER_DYNAMIC * (np.mean(dynamics) - 4) - 10 * np.log10(len(dynamics)))
    return float(np.median(found)) if found else NOTE_LEVEL_AT_MF
