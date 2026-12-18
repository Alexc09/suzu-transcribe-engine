"""Runs sfizz on one patch: a list of notes and controller curves in seconds -> a WAV file."""
import os
import re
import struct
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from .loudness import RATE

TICKS = 5000  # for half a second, so one tick is 0.1 ms
NAMES = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
SLIDE_IN, SLIDE_OUT = 0.07, 0.8  # seconds; the library's own 0.2 and 0.5 leave a hole of 4 to 8 dB between slurred notes
# Without this sfizz reads recordings while it plays, and on a busy computer now and then a note stays silent
LOAD_WHOLE = "<control>\nhint_ram_based=1"
BLOCK = 256  # samples; notes start on the sample in any case
MOST_VOICES = 128
FARTHEST_STRETCH = 24  # semitones that a patch may go beyond its recorded range


def number(key: str) -> int:
    if key.lstrip("-").isdigit():
        return int(key)
    name, sign, octave = re.fullmatch(r"([a-g])([#b]?)(-?\d+)", key.lower()).groups()
    return 12 * (int(octave) + 1) + NAMES[name] + (sign == "#") - (sign == "b")


class Library:
    def __init__(self, folder: Path, sfizz: Path, work: Path):
        self.folder, self.sfizz, self.work = folder, sfizz, work

    def patch(self, name: str) -> Path:
        """A copy in which the lowest and highest recorded notes also serve the keys beyond them, or they are silent.

        "a.sfz" as it is named in instruments.json; "a.sfz+b.sfz" plays both; "a.sfz@36-48" uses only those keys.
        """
        first = self.folder / name.split("+")[0].split("@")[0]
        wider = first.with_name("wider " + re.sub(r"[/\\]", "-", name.replace(".sfz", "")) + ".sfz")
        if wider.exists():
            return wider
        texts = []
        for single in name.split("+"):
            file, _, span = single.partition("@")
            original = self.folder / file
            text = original.read_text(errors="replace")
            if "default_path" in text:  # the piano: it has every key
                texts.append(text)
                continue
            texts.append(_widened(text, original.parent, span))
        partial = wider.with_name(f"{wider.name}.{os.getpid()}-{threading.get_ident()}")
        partial.write_text("\n".join([LOAD_WHOLE, *texts]))
        partial.rename(wider)
        return wider

    def recordings(self, name: str) -> set[str]:
        """The files that a patch plays, or for the piano their folder. In small letters, because the patches do not
        write the names as the files do, and sfizz does not mind."""
        patch = self.patch(name)
        text = patch.read_text()
        found = re.findall(r"default_path=(\S.*\S)", text) or re.findall(r"\bsample=(.+?\.(?:wav|flac))", text)
        return {os.path.relpath(patch.parent / path.replace("\\", "/"), self.folder).lower() for path in found}

    def play(self, patch: str, notes: list[tuple[float, float, int, int]], controls: list[tuple[float, int, int]],
             seconds: float, label: str, bend: int = 0) -> Path:
        """notes: (start, end, key, speed). controls: (time, controller, value). bend: in cents. Raises RuntimeError."""
        events = [(time, 1, bytes((0xB0, number_, value))) for time, number_, value in controls]
        wheel = 8192 + round(8191 * bend / 200)
        events.append((0.0, 0, bytes((0xE0, wheel & 127, wheel >> 7))))
        for start, end, key, velocity in notes:
            events += [(start, 3, bytes((0x90, key, velocity))), (max(end, start + 0.01), 2, bytes((0x80, key, 0)))]
        events.append((seconds, 4, b"\xff\x2f\x00"))
        track, before = bytearray(b"\x00\xff\x51\x03\x07\xa1\x20"), 0
        for time, _, data in sorted(events, key=lambda event: (round(event[0] * 2 * TICKS), event[1])):
            tick = round(time * 2 * TICKS)
            track += _variable(tick - before) + data
            before = tick
        midi, wav = self.work / f"{label}.mid", self.work / f"{label}.wav"
        midi.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 0, 1, TICKS) + b"MTrk" + struct.pack(">I", len(track)) + track)
        run = subprocess.run([self.sfizz, "--sfz", self.patch(patch), "--midi", midi, "--wav", wav, "-s", str(RATE),
                              "-b", str(BLOCK), "-p", str(MOST_VOICES), "--use-eot"],
                             capture_output=True, text=True, check=False)
        midi.unlink()
        if run.returncode or not wav.exists():
            raise RuntimeError(f"sfizz, {patch}: {run.stderr[-500:]}{run.stdout[-500:]}")
        return wav


def _widened(text: str, folder: Path, span: str) -> str:
    if "trigger=legato" in text:
        groups = re.split(r"(?=<group>)", text)
        for index, group in enumerate(groups):
            if "trigger=legato" in group:
                group = re.sub(r"ampeg_vel2attack=\S+", "", group)
                groups[index] = re.sub(r"ampeg_attack=\S+", f"ampeg_attack={SLIDE_IN}", group)
        text = re.sub(r"off_time=\S+", f"off_time={SLIDE_OUT}", "".join(groups))
    text = re.sub(r'#include "([^"]+)"', lambda found: (folder / found[1]).read_text(errors="replace"), text)
    text = re.sub(r"//.*", "", text)
    text = re.sub(r"\bkey=(\S+)", r"lokey=\1 hikey=\1 pitch_keycenter=\1", text)
    if span:
        low, high = map(int, span.split("-"))
        pieces = re.split(r"(?=<(?:region|group|global|control|curve)>)", text)
        text = "".join(piece for piece in pieces if not piece.startswith("<region>")
                       or low <= number(re.search(r"\blokey=(\S+)", piece)[1]) <= high)
    text = _wider(text, "lokey", min, -FARTHEST_STRETCH)
    return _wider(text, "hikey", max, FARTHEST_STRETCH)


def _wider(text: str, word: str, outermost: Callable, more: int) -> str:
    """The outermost recordings also play the keys beyond them, but not farther than that."""
    if keys := [number(key) for key in re.findall(rf"\b{word}=(\S+)", text)]:
        edge = outermost(keys)
        farthest = min(127, max(0, edge + more))
        text = re.sub(rf"\b{word}=(\S+)", lambda found: f"{word}={farthest}" if number(found[1]) == edge else found[0],
                      text)
    return text


def _variable(value: int) -> bytes:
    out = [value & 127]
    while value := value >> 7:
        out.append(value & 127 | 128)
    return bytes(reversed(out))
