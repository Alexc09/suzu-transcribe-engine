"""Reads a MusicXML score of the transcription site into notes with real times, and a loudness curve for each part."""
import bisect
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from ..notation import STEP_SEMITONES

DYNAMICS = {name: level for level, name in enumerate(("ppp", "pp", "p", "mp", "mf", "f", "ff", "fff"))}
USUAL_DYNAMIC = DYNAMICS["mf"]
CHANGE_TAKES = 0.06  # quarter notes from one dynamic to the next
STEPS, SHARPS = "CDEFGAB", "FCGDAEB"
MARKS = ("staccato", "accent", "strong-accent", "tenuto", "trill-mark", "tremolo", "harmonic", "arpeggiate")


@dataclass
class Note:
    start: float  # in quarter notes from the start of the piece
    end: float
    key: int | None  # the sounding MIDI key; None: a drum
    voice: str
    marks: set = field(default_factory=set)
    slur: int | None = None
    upper: int = 2  # how many semitones a trill goes up
    at: float = 0.0  # in seconds
    until: float = 0.0
    louder: float = 0.0  # dB, from the phrase it is in


class Clock:
    """Quarter notes -> seconds. The tempo changes only where the score says so."""

    def __init__(self, changes: list[tuple[float, float]]):
        self.places, self.tempos, self.seconds = [], [], []
        now = 0.0
        for place, tempo in changes or [(0.0, 120.0)]:
            if self.places:
                now += (place - self.places[-1]) * 60 / self.tempos[-1]
            self.places.append(place)
            self.tempos.append(tempo)
            self.seconds.append(now)

    def __call__(self, quarters: float) -> float:
        index = max(0, bisect.bisect_right(self.places, quarters) - 1)
        return self.seconds[index] + (quarters - self.places[index]) * 60 / self.tempos[index]


class Part:
    def __init__(self, identity: str, name: str, instrument: str):
        self.id, self.name, self.instrument = identity, name, instrument
        self.notes: list[Note] = []
        self.dynamics: list[tuple[float, str]] = []
        self.hairpins: list[tuple[float, float, int]] = []  # start, end, +1 or -1
        self.curve: list[tuple[float, float]] = []  # (quarter notes, loudness from 0 = ppp to 7 = fff)
        self.arch: list[tuple[float, float]] = []  # (quarter notes, dB more than the curve says)

    def make_curve(self) -> None:
        steady = [(at, DYNAMICS["p"] if name == "fp" else DYNAMICS[name]) for at, name in self.dynamics
                  if name in DYNAMICS or name == "fp"]
        events = sorted([(at, 1, level) for at, level in steady] + [(a, 2, (b, way)) for a, b, way in self.hairpins],
                        key=lambda event: event[:2])
        now, curve = USUAL_DYNAMIC, [(0.0, float(USUAL_DYNAMIC))]
        for at, kind, value in events:
            if kind == 1:
                if value != now:
                    curve += [(at - CHANGE_TAKES, float(now)), (at, float(value))]
                now = value
                continue
            end, way = value
            reached = next((level for place, level in steady if abs(place - end) < 0.01), None)
            if reached is None or (reached - now) * way <= 0:  # it leads to no dynamic of its own: one step
                reached = min(DYNAMICS["fff"], max(0, now + way))
            curve += [(at, float(now)), (end, float(reached))]
            now = reached
        self.curve = curve

    def strike(self) -> None:
        """sfz and fp: the notes that start there are accented."""
        places = {at for at, name in self.dynamics if name in ("sfz", "fp")}
        for note in self.notes:
            if note.start in places:
                note.marks.add("accent")


class Score:
    def __init__(self, path: Path):
        root = ET.parse(path).getroot()
        if next(root.iter("repeat"), None) is not None or next(root.iter("ending"), None) is not None:
            raise ValueError("repeats: the transcriber writes every bar out, so they are not played here")
        entries = {entry.get("id"): entry for entry in root.iter("score-part")}
        tempos: list[tuple[float, float]] = []
        self.parts: list[Part] = []
        self.bars: list[float] = []  # where each bar starts, in quarter notes
        quarters = 0.0
        for element in root.findall("part"):
            entry = entries[element.get("id")]
            part = Part(element.get("id"), entry.findtext("part-name", ""),
                        entry.findtext("score-instrument/instrument-name", ""))
            reader = _Reader(part, tempos)
            quarters = max(quarters, reader.read(element))
            self.bars = max(self.bars, reader.bars, key=len)
            self.parts.append(part)
        clock = Clock(sorted(tempos))
        self.clock, self.quarters, self.seconds = clock, quarters, clock(quarters)
        for part in self.parts:
            part.make_curve()
            part.strike()
        self._set_times()

    def _set_times(self) -> None:
        for part in self.parts:
            for note in part.notes:
                note.at, note.until = self.clock(note.start), self.clock(note.end)


class _Reader:
    def __init__(self, part: Part, tempos: list):
        self.part, self.tempos = part, tempos
        self.divisions, self.shift, self.sharps = 1, 0, 0
        self.now = self.last_length = 0.0
        self.ties: dict[int | None, Note] = {}
        self.slur, self.slurs = None, 0
        self.pizzicato = False
        self.wedge = None
        self.bars: list[float] = []

    def read(self, element) -> float:
        bar_start = 0.0
        for measure in element.findall("measure"):
            self.now = farthest = bar_start
            self.bars.append(bar_start)
            for child in measure:
                if child.tag == "attributes":
                    self._attributes(child)
                elif child.tag in ("backup", "forward"):
                    step = int(child.findtext("duration")) / self.divisions
                    self.now += step if child.tag == "forward" else -step
                elif child.tag == "direction":
                    self._direction(child)
                elif child.tag == "note":
                    self._note(child)
                farthest = max(farthest, self.now)
            bar_start = farthest
        return bar_start

    def _attributes(self, element) -> None:
        self.divisions = int(element.findtext("divisions", self.divisions))
        self.sharps = int(element.findtext("key/fifths", self.sharps))
        if (change := element.find("transpose")) is not None:
            self.shift = int(change.findtext("chromatic", "0")) + 12 * int(change.findtext("octave-change", "0"))

    def _direction(self, element) -> None:
        at = self.now + int(element.findtext("offset", "0")) / self.divisions
        for sound in element.iter("sound"):
            if sound.get("tempo"):
                self.tempos.append((at, float(sound.get("tempo"))))
            if sound.get("pizzicato"):
                self.pizzicato = sound.get("pizzicato") == "yes"
        for dynamics in element.iter("dynamics"):
            self.part.dynamics.append((at, dynamics[0].tag))
        for wedge in element.iter("wedge"):
            if wedge.get("type") == "stop" and self.wedge:
                self.part.hairpins.append((self.wedge[0], at, self.wedge[1]))
                self.wedge = None
            elif wedge.get("type") != "stop":
                self.wedge = (at, 1 if wedge.get("type") == "crescendo" else -1)

    def _note(self, element) -> None:
        in_chord, grace = element.find("chord") is not None, element.find("grace") is not None
        length = int(element.findtext("duration", "0")) / self.divisions
        start = self.now - self.last_length if in_chord else self.now
        if not in_chord:
            self.now += length
            self.last_length = length
        if element.find("rest") is not None:
            return
        slurs = {slur.get("type") for slur in element.iter("slur")}
        if "start" in slurs:
            self.slurs += 1
            self.slur = self.slurs
        slur = self.part.notes[-1].slur if in_chord else self.slur  # it stands at the first note of a chord only
        key, upper = self._key(element)
        ties = {tie.get("type") for tie in element.findall("tie")}
        if "stop" in ties and key in self.ties:
            note = self.ties.pop(key)
            note.end = start + length
        else:
            note = Note(start, start + length, key, element.findtext("voice", "1"), self._marks(element, grace),
                        slur, upper)
            self.part.notes.append(note)
        if "start" in ties:
            self.ties[key] = note
        if "stop" in slurs:
            self.slur = None

    def _key(self, element) -> tuple[int | None, int]:
        pitch = element.find("pitch")
        if pitch is None:
            return None, 0
        step, octave = pitch.findtext("step"), int(pitch.findtext("octave"))
        written = 12 * (octave + 1) + STEP_SEMITONES[step] + int(pitch.findtext("alter", "0"))
        above = STEPS[(STEPS.index(step) + 1) % 7]  # a trill goes to the next note of the key
        sharp = above in SHARPS[:max(0, self.sharps)]
        flat = self.sharps < 0 and above in SHARPS[self.sharps:]
        higher = 12 * (octave + 1 + (above == "C")) + STEP_SEMITONES[above] + sharp - flat
        return written + self.shift, max(1, min(3, higher - written))

    def _marks(self, element, grace: bool) -> set[str]:
        marks = {name for name in MARKS if next(element.iter(name), None) is not None}
        if "trill-mark" in marks and element.find("pitch") is None:  # on a drum that is a roll
            marks = marks - {"trill-mark"} | {"tremolo"}
        return marks | ({"grace"} if grace else set()) | ({"pizzicato"} if self.pizzicato else set())
