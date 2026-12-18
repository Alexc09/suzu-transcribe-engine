"""One part of the score -> what the sampler has to play: which recording fits each note, when its key goes down, how
loud it must be. data/orchestra says which recordings an instrument has and how loud and how late each of them sounds."""
import copy
import itertools
import re
from dataclasses import dataclass, field

import numpy as np
from scipy.ndimage import uniform_filter1d

from .loudness import decibels, powers, smooth
from .notes import Note, Part, Score

LEAD = 1.0  # seconds of silence in front, for notes whose key goes down before the beat; cut off at the end
TAIL = 3.0  # seconds after the last bar, like MuseScore
OVERLAP = 0.06  # seconds that a slurred note is still held into the next one; this makes the patch slide over
NOTE_LEVEL_AT_MF = -30.0  # dB; only the differences matter, the finished sound is set to its loudest moment
GRACE_SECONDS, ROLL_SECONDS, STROKE_SECONDS, TRILL_SECONDS = 0.09, 0.045, 0.085, 0.075
LOUDER = {"accent": 3.0, "strong-accent": 4.5}
STRUCK = ("staccato", "pizzicato", "hit", "roll")  # the key speed makes these loud, for the others a controller does
EVEN_OUT = 0.7  # how much of the difference between the recordings of one patch is taken away
STEADIER, STEADIER_MOST_DB, STEADIER_WINDOW = 0.6, 6.0, 120  # how much of the wavering inside a held note goes away
ATTACK_SECONDS = 0.35
RING_SECONDS = 4.0  # after the key is up; then there is nothing left of any held note
DETUNE = (0, 4, -4, 7)  # cents: two horns that play the same recording would sound like one
SEED = 7


def strength(dynamic):
    """0 = ppp ... 7 = fff -> the controller or key speed, 1 to 127. The tone colour follows it."""
    return np.clip(40 + 12 * np.asarray(dynamic), 1, 127)


def key_speed(role: str, loud: float) -> int:
    """How fast the key goes down. It makes struck notes loud; for the others it only changes how they begin."""
    return round(loud) if role in STRUCK else 127 if role == "accent" else 100


def _rounded(values: np.ndarray, milliseconds: float) -> np.ndarray:
    """Without corners: twice a running mean, which is nearly a bell curve of this width and much quicker."""
    size = max(1, round(milliseconds * 6 ** 0.5))
    return uniform_filter1d(uniform_filter1d(values, size), size)


@dataclass
class Run:
    """One run of the sampler: one patch, and for legato one player at a time."""
    role: str
    notes: list = field(default_factory=list)  # (start, end, key, speed)
    offsets: list = field(default_factory=list)  # (seconds, dB)
    free_at: float = -9.0


class Player:
    def __init__(self, part: Part, score: Score, info: dict, measured: dict, strengths: list, seed: int):
        self.part, self.info, self.measured, self.strengths = part, info, measured, strengths
        places, self.dynamic = zip(*part.curve)
        places = [score.clock(max(0.0, place)) for place in places]
        self.places = np.maximum.accumulate(places) + 1e-6 * np.arange(len(places))
        self.arch = [np.array(values) for values in zip(*[(score.clock(place), more / info["step"])
                                                         for place, more in part.arch])]  # in dynamic steps
        self.seconds = LEAD + score.seconds + TAIL
        self.random = np.random.default_rng([SEED, seed])
        self.new_slur = itertools.count(-1, -1)
        self.runs: list[Run] = []
        digit = re.search(r" (\d+)$", part.name)
        self.bend = DETUNE[(int(digit[1]) - 1) % len(DETUNE)] if digit else 0

    def dynamic_at(self, seconds):
        written = np.interp(seconds, self.places, self.dynamic)
        return written + np.interp(seconds, *self.arch, left=0, right=0) if self.arch else written

    def patch(self, run: Run) -> str:
        return self.info["patches"].get(run.role) or self.info["patches"]["hit"]

    def controls(self, times: np.ndarray) -> list[tuple[float, int, int]]:
        """The dynamics as controller 1. Controller 21 is the vibrato of the strings.
        times: where in the score each millisecond of the run lies."""
        values = np.round(strength(self.dynamic_at(times[::20] - LEAD))).astype(int)
        changed = np.flatnonzero(np.diff(values, prepend=-1))
        return [(0.0, 21, 25)] + [(int(i) * 0.02, 1, int(values[i])) for i in changed]

    def stretches(self, run: Run) -> list[tuple[int, int]]:
        """The parts of the score in which the run sounds, as milliseconds from and to. The sampler plays only these,
        one right after the other, because it needs time for silence as well."""
        whole = round(self.seconds * 100) * 10
        if run.role in ("hit", "roll"):  # bells and cymbals ring for a long time
            return [(0, whole)]
        found: list[list[int]] = []
        for start, end, *_ in sorted(run.notes):  # in steps of 10 ms, which are whole samples
            start, end = max(0, int(start * 100 - 30) * 10), min(whole, int((end + RING_SECONDS) * 100) * 10)
            if found and start <= found[-1][1] + 1000:
                found[-1][1] = max(found[-1][1], end)
            else:
                found.append([start, end])
        return [(start, end) for start, end in found]

    @staticmethod
    def close_together(run: Run, stretches: list[tuple[int, int]]) -> list[tuple]:
        """The notes of the run at their places in what the sampler plays."""
        starts = np.array([start for start, _ in stretches])
        left_out = starts - np.cumsum([0] + [end - start for start, end in stretches[:-1]])
        away = [left_out[np.searchsorted(starts, note[0] * 1000, "right") - 1] / 1000 for note in run.notes]
        return [(note[0] - less, note[1] - less, *note[2:]) for note, less in zip(run.notes, away, strict=True)]

    # --- the notes ---------------------------------------------------------------------------------------------------

    def plan(self) -> list[Run]:
        notes = self._written_out(self.part.notes)
        together: dict = {}
        for note in notes:
            together[round(note.at, 3)] = together.get(round(note.at, 3), 0) + 1
        steady = []
        chains: list[list[Note]] = []
        for note in notes:
            role = self.role(note)
            if role != "legato":
                steady.append((note, role))
                continue
            fitting = [chain for chain in chains if chain[-1].slur == note.slur and chain[-1].key != note.key
                       and abs(chain[-1].until - note.at) < 0.03]
            if fitting:
                min(fitting, key=lambda chain: abs(chain[-1].key - note.key)).append(note)
            else:
                chains.append([note])
        for chain in sorted(chains, key=lambda chain: chain[0].at):
            if len(chain) == 1:  # a slur over a repeated note, or a held note next to a slur
                steady.append((chain[0], "sustain"))
            else:
                self._slurred(chain, together)
        by_role: dict[str, Run] = {}
        for note, role in sorted(steady, key=lambda pair: pair[0].at):
            run = by_role.setdefault(role, Run(role))
            end = note.until - (0.02 if "tenuto" in note.marks else 0.05)
            if "staccato" in note.marks:
                end = note.at + (note.until - note.at) / 2
            self._add(run, note, self._late(role, note), end, together)
        self.runs += by_role.values()
        for run in self.runs:
            self._let_go_first(run)
        return self.runs

    def _written_out(self, notes: list[Note]) -> list[Note]:
        """Grace notes, trills, rolls and repeated strokes as single notes."""
        out, waiting = [], []
        for note in sorted(notes, key=lambda note: note.at):
            if "grace" in note.marks:
                waiting.append(note)
                continue
            out += self._graces(waiting, note)
            waiting = []
            if "arpeggiate" in note.marks and note.key is not None:
                below = sum(other.start == note.start and other.voice == note.voice and other.key < note.key
                            and "grace" not in other.marks for other in notes)
                note.at += min(below * ROLL_SECONDS, (note.until - note.at) / 2)
            out += self._repeated(note)
        return out

    def _graces(self, graces: list[Note], main: Note) -> list[Note]:
        """They take their time from the note before, and slide into the main note where the instrument can."""
        if graces and main.slur is None and "legato" in self.info["patches"] and self.role(main) == "sustain":
            main.slur = next(self.new_slur)
        for back, grace in enumerate(reversed(graces), 1):
            grace.at, grace.until = main.at - back * GRACE_SECONDS, main.at - (back - 1) * GRACE_SECONDS
            grace.slur = main.slur
            if main.slur is None:
                grace.marks.add("staccato")
        return graces

    def _repeated(self, note: Note) -> list[Note]:
        """A trill, or a tremolo that the library has no recording of."""
        patches = self.info["patches"].keys()
        trill, length = "trill-mark" in note.marks, note.until - note.at
        strokes = "tremolo" in note.marks and "roll_key" not in self.info and patches & {"staccato", "hit"} \
            and not patches & {"tremolo", "roll"}  # a choir and an organ just hold the note
        step = TRILL_SECONDS if trill else STROKE_SECONDS
        if not (trill or strokes) or length < 2 * step:
            return [note]
        count, found = max(2, round(length / step)), []
        slur = note.slur or next(self.new_slur)
        for index in range(count):
            stroke = copy.copy(note)
            stroke.marks = note.marks - ({"accent", "strong-accent"} if index or trill else set())
            stroke.slur = slur if trill else None
            if not trill:
                stroke.marks.add("staccato")
            stroke.at, stroke.until = note.at + length * index / count, note.at + length * (index + 1) / count
            if trill and index % 2:
                stroke.key = note.key + note.upper
            found.append(stroke)
        return found

    def role(self, note: Note) -> str:
        """Which of the instrument's patches plays this note."""
        patches, marks = self.info["patches"], note.marks
        if "hit" in patches:
            return "roll" if "tremolo" in marks and ("roll" in patches or "roll_key" in self.info) else "hit"
        if "harmonic" in marks and "harmonic" in patches and note.key >= self.info["harmonics_from"]:
            return "harmonic"
        for mark in ("pizzicato", "tremolo"):
            if mark in marks and mark in patches:
                return mark
        if "staccato" in marks and "staccato" in patches and note.slur is None and note.until - note.at < 0.8:
            return "staccato"
        if note.slur is not None and "legato" in patches and "staccato" not in marks:
            return "legato"
        if marks & LOUDER.keys() and "accent" in patches:
            return "accent"
        return "sustain"

    def _measured(self, role: str, what: str, note: Note):
        """Of the recording nearest to this note."""
        keys = self.measured[role]["keys"]
        index = 0 if note.key is None else min(range(len(keys)), key=lambda index: abs(keys[index] - note.key))
        return self.measured[role][what][index]

    def _late(self, role: str, note: Note, slurred: bool = False) -> float:
        late = self._measured(role, "late", note)
        return late[slurred] if isinstance(late, list) else late

    def _slurred(self, chain: list[Note], together: dict) -> None:
        begins = chain[0].at - self._late("legato", chain[0])
        run = next((run for run in self.runs if run.free_at < begins - 0.05), None)
        if not run:
            run = Run("legato")
            self.runs.append(run)
        for index, note in enumerate(chain):
            following = chain[index + 1] if index + 1 < len(chain) else None
            end = following.at - self._late("legato", following, True) + OVERLAP if following else note.until - 0.03
            self._add(run, note, self._late("legato", note, index > 0), end, together)
        run.free_at = chain[-1].until

    def _add(self, run: Run, note: Note, late: float, end: float, together: dict) -> None:
        shake = float(np.clip(self.random.normal(0, 0.005), -0.01, 0.01))
        louder = float(np.clip(self.random.normal(0, 0.5), -1, 1)) + note.louder
        louder += max((more for mark, more in LOUDER.items() if mark in note.marks), default=0.0)
        if self.info.get("shares_chords"):
            louder -= 5 * np.log10(together[round(note.at, 3)])
        if note.key is None:
            key = self.info["roll_key"] if run.role == "roll" else self.info["key"]
        else:
            key = note.key + self.info.get("shift", {}).get(run.role, 0)
            louder -= EVEN_OUT * self._measured(run.role, "spread", note)
        loud = float(strength(self.dynamic_at(note.at)))
        start = note.at - late + shake
        run.notes.append((LEAD + start, LEAD + max(end, start + 0.04), int(np.clip(key, 0, 127)),
                          key_speed(run.role, loud)))
        run.offsets.append((note.at + shake, louder))

    @staticmethod
    def _let_go_first(run: Run) -> None:
        """A key must be up before it goes down again, or the end of the first note silences the second."""
        kept: list = []
        for note in sorted(run.notes):  # two voices that meet on one pitch are one key
            twin = next((i for i in range(max(0, len(kept) - 20), len(kept))
                         if kept[i][2] == note[2] and note[0] - kept[i][0] < 0.06), None)
            if twin is None:
                kept.append(note)
            else:
                kept[twin] = (kept[twin][0], max(kept[twin][1], note[1]), *kept[twin][2:])
        run.notes = kept
        following: dict[int, float] = {}
        for index in reversed(range(len(run.notes))):
            start, end, key, speed = run.notes[index]
            run.notes[index] = (start, min(end, following.get(key, end) - 0.015), key, speed)
            following[key] = start

    # --- how loud ----------------------------------------------------------------------------------------------------

    def gain(self, run: Run, notes: list, sound: np.ndarray, times: np.ndarray) -> np.ndarray:
        """dB for each millisecond: what the score wants, less what the patch gives by itself at that strength.
        sound: what the sampler made of `notes`. times: where in the score each of its milliseconds lies."""
        times = times - LEAD
        dynamic = self.dynamic_at(times)
        own = np.interp(strength(dynamic), self.strengths, self.measured[run.role]["levels"])
        wanted = NOTE_LEVEL_AT_MF + self.info["level"] + self.info["step"] * (dynamic - 4)
        moments: dict = {}
        for at, louder in sorted(run.offsets):
            moments.setdefault(round(at, 2), []).append(louder)
        starts, each = np.array(list(moments)), np.array([np.mean(values) for values in moments.values()])
        offset = each[np.maximum(0, np.searchsorted(starts - 0.03, times, "right") - 1)]
        gain = _rounded(wanted - own + offset, 10)
        if run.role in ("legato", "sustain"):
            power = powers(sound)[:len(gain)]
            gain[:len(power)] += self._steadier(notes, power)
        return gain

    def _steadier(self, notes: list, power: np.ndarray) -> np.ndarray:
        """Recorded players waver by several dB inside a note and where a slur goes on to the next. Part of that goes
        away here, but only while a key is down: attacks and the silence between two notes stay."""
        level = decibels(smooth(power, 30))
        change = np.clip(self.info.get("steadier", STEADIER) * (_rounded(level, STEADIER_WINDOW) - level),
                         -STEADIER_MOST_DB, STEADIER_MOST_DB)
        is_held, until = np.zeros(len(power)), -1.0
        for start, end, *_ in sorted(notes):
            begins = start if start <= until else start + ATTACK_SECONDS  # or it would soften the attack
            until = max(until, end)
            is_held[round(begins * 1000):round((until - 0.1) * 1000)] = 1
        return change * _rounded(is_held, 20)
