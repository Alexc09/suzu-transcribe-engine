"""Playing that is less even, by rules and never by chance: phrases that swell and breathe, the melody a little ahead,
and a solo player under each string section. All of it comes from the score alone, never from a recording.
`human` in data/config.json holds how
strong each of them is; at 0 nothing at all changes.

The phrase rules follow the KTH rule system (phrase arch, high loud, punctuation; Friberg, Bresin and Sundberg 2006).
"""
import copy
from dataclasses import dataclass

import numpy as np

from .notes import Note, Part, Score

ARCH_STEP = 0.25  # quarter notes between two points of an arch
MELODY_MARKING = 0.5  # dynamic steps within which two parts count as marked equally loud
AT_ONCE = 0.02  # quarter notes


@dataclass
class Moment:
    """What a part starts at one time."""
    start: float
    end: float
    key: int  # the highest
    notes: list[Note]


def moments(part: Part) -> list[Moment]:
    pitched = sorted((note for note in part.notes if note.key is not None and "grace" not in note.marks),
                     key=lambda note: note.start)
    found: list[Moment] = []
    for note in pitched:
        if found and note.start - found[-1].start < AT_ONCE:
            last = found[-1]
            last.end, last.key = max(last.end, note.end), max(last.key, note.key)
            last.notes.append(note)
        else:
            found.append(Moment(note.start, note.end, note.key, [note]))
    return found


def phrases(part: Part, rules: dict) -> list[list[Moment]]:
    """A phrase ends at a rest, at a long note once it is long enough, or at the end of a slur once it is very long."""
    found: list[list[Moment]] = []
    line = moments(part)
    for index, moment in enumerate(line):
        if not found:
            found.append([])
        found[-1].append(moment)
        if index + 1 == len(line):
            break
        following = line[index + 1]
        slurs = {note.slur for note in moment.notes} - {None}
        goes_on = bool(slurs & {note.slur for note in following.notes})
        so_far = moment.end - found[-1][0].start
        is_long = moment.end - moment.start >= rules["long_note_quarters"]
        if following.start - max(each.end for each in found[-1]) >= rules["rest_quarters"] or not goes_on and (
                so_far >= rules["least_quarters"] and is_long or so_far >= rules["most_quarters"] and bool(slurs)):
            found.append([])
    return found


def _under_hairpins(part: Part, start: float, end: float) -> float:
    """The share of this time in which the part has a written crescendo or diminuendo."""
    return sum(max(0.0, min(end, b) - max(start, a)) for a, b, _ in part.hairpins) / (end - start)


def _add_arch(part: Part, points) -> None:
    """Where two voices overlap, the arch of the first one goes to its end."""
    last = part.arch[-1][0] if part.arch else -1.0
    part.arch += [point for point in points if point[0] > last]


def shape_phrases(part: Part, clock, rules: dict, strength: float) -> None:
    """Gives the part its arches (`part.arch`), makes the high notes of a line louder, and shortens the last one."""
    found = phrases(part, rules)
    for index, phrase in enumerate(found):
        start, end = phrase[0].start, max(moment.end for moment in phrase)
        if len(phrase) < 2 or end - start < rules["shortest_quarters"]:
            _add_arch(part, [(start, 0.0), (end, 0.0)])
            continue
        depth = strength * rules["arch_db"]
        if _under_hairpins(part, start, end) > rules["hairpins_lead_from_share"]:
            depth *= rules["arch_share_under_hairpins"]
        places = np.linspace(start, end, max(3, round((end - start) / ARCH_STEP) + 1))
        x, peak = (places - start) / (end - start), rules["peak_at"]
        away = np.where(x < peak, (peak - x) / peak, (x - peak) / (1 - peak))
        _add_arch(part, zip(places.tolist(), (depth * (1 / 3 - away ** 2)).tolist()))  # 1/3: the mean stays as it was
        lengths = [moment.end - moment.start for moment in phrase]
        middle = np.average([moment.key for moment in phrase], weights=lengths)
        for moment in phrase:
            higher = np.clip((moment.key - middle) / 12 * rules["high_db_per_octave"],
                             -rules["high_most_db"], rules["high_most_db"])
            for note in moment.notes:
                note.louder += strength * float(higher)
        if index + 1 < len(found) and found[index + 1][0].start - end < rules["rest_quarters"]:
            for note in phrase[-1].notes:  # where a rest follows, there is a breath already
                if abs(note.end - end) < AT_ONCE:
                    note.until -= strength * min(rules["breath_most_seconds"],
                                                 rules["breath_share"] * (note.until - note.at))


def melody(score: Score) -> list[str | None]:
    """For each bar the part with the melody: of the parts with the loudest marking the one with the highest line that
    moves. None: nothing moves."""
    lines = {part.id: moments(part) for part in score.parts}
    ends, found = [*score.bars[1:], np.inf], []
    for start, end in zip(score.bars, ends):
        moving = []
        for part in score.parts:
            here = [moment for moment in lines[part.id] if start <= moment.start < end]
            if len({moment.key for moment in here}) > 1:
                places, dynamics = zip(*part.curve)
                loud = np.mean([np.interp(moment.start, places, dynamics) for moment in here])
                moving.append((loud, np.mean([moment.key for moment in here]), part.id))
        loudest = max((loud for loud, *_ in moving), default=0)
        found.append(max(((high, name) for loud, high, name in moving if loud >= loudest - MELODY_MARKING),
                         default=(0, None))[1])
    return found


def lead_melody(score: Score, seconds: float) -> None:
    """The melody comes half of it before the beat and all others half of it after, so the bars stay where they are."""
    leading = melody(score)
    for part in score.parts:
        def moved(place: float, part=part) -> float:
            bar = int(np.searchsorted(score.bars, place + AT_ONCE, "right")) - 1
            return -seconds / 2 if leading[bar] == part.id else seconds / 2
        for note in part.notes:
            note.at, note.until = note.at + moved(note.start), note.until + moved(note.end)


def soloist(part: Part) -> Part:
    """One player of a section: always the highest note, and only bowed, held ones. The short and plucked solo
    recordings are uneven, and one of them is nearly silent."""
    alone = copy.copy(part)
    graces = [note for note in part.notes if "grace" in note.marks]
    highest = [max(moment.notes, key=lambda note: note.key) for moment in moments(part)]
    alone.notes = [copy.copy(note) for note in sorted(graces + highest, key=lambda note: note.start)
                   if not note.marks & {"tremolo", "harmonic", "staccato", "pizzicato"}]
    return alone


def perform(score: Score, rules: dict) -> None:
    """Changes the notes of the score."""
    strengths = rules["strengths"]
    if strengths["phrases"]:
        for part in score.parts:
            shape_phrases(part, score.clock, rules["phrases"], strengths["phrases"])
    if strengths["melody_lead"]:
        lead_melody(score, strengths["melody_lead"] * rules["melody_lead"]["seconds"])
