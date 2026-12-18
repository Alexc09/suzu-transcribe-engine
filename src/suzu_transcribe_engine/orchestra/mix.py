"""Everything together: each part is played, set to its loudness, seated in the hall and added up. Block by block, so
that 20 minutes of a full orchestra fit into the memory."""
import itertools
import json
import os
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

from .. import settings
from . import human, lacking
from .hall import BLOCK, Hall
from .loudness import RATE
from .notes import Part, Score
from .player import LEAD, TAIL, Player, Run
from .sampler import Library

FOLDER = settings.ROOT / "data/orchestra"
LOWEST_HERTZ = 28  # below is only rumble of the recordings
FADE_SECONDS = 0.5
_PLACES = np.arange(RATE) * 1000 / RATE
MILLISECOND = _PLACES.astype(np.int32)  # in which each sample of a second lies, and how far into it
BETWEEN = (_PLACES - MILLISECOND).astype(np.float32)


def instruments() -> dict:
    return json.loads((FOLDER / "instruments.json").read_text())


def pieces(sound: np.ndarray, gain: np.ndarray, starts_at: int) -> Iterator[tuple[int, np.ndarray]]:
    """The seconds in which something sounds, with their loudness and the sample of the score that they start at.
    gain: dB for each millisecond of the sound."""
    factor = 10 ** (np.append(gain, gain[-1]) / 20).astype(np.float32)
    for start in range(0, len(sound), RATE):
        piece = np.asarray(sound[start:start + RATE])
        if not piece.any():
            continue
        piece = piece.astype(np.float32) / (32768 if piece.dtype.kind == "i" else 1)
        places = np.minimum(start // RATE * 1000 + MILLISECOND[:len(piece)], len(gain) - 1)
        here = factor[places]
        piece *= (here + (factor[places + 1] - here) * BETWEEN[:len(piece)])[:, None]
        yield starts_at + start, piece


class Orchestra:
    """Plays the parts of one score. `work` is an empty folder. rules: `human` in data/config.json."""

    def __init__(self, score_path: Path, samples: Path, sampler: Path, work: Path, rules: dict | None = None):
        self.score_path, self.work = score_path, work
        self.score = Score(score_path)
        self.library = Library(samples, sampler, work)
        self.instruments, self.levels = instruments(), json.loads((FOLDER / "levels.json").read_text())
        self.samples = round((LEAD + self.score.seconds + TAIL) * RATE)
        playing = [part for part in self.score.parts if part.notes]
        self.lacking = [part for part in playing if part.instrument not in self.instruments]
        self.rules = rules or settings.config()["render"]["orchestra"]["human"]
        human.perform(self.score, self.rules)
        self.players = [(part, self._player(part, index)) for index, part in enumerate(playing)
                        if part.instrument in self.instruments]
        if strength := self.rules["strengths"]["solo_strings"]:
            self.players += [(part, self._soloist(part, index, strength)) for index, part in enumerate(playing)
                             if "solo" in self.instruments.get(part.instrument, {})]

    def _player(self, part: Part, index: int) -> Player:
        return Player(part, self.score, self.instruments[part.instrument], self.levels["patches"][part.instrument],
                      self.levels["strengths"], index)

    def _soloist(self, part: Part, index: int, strength: float) -> Player:
        section = self.instruments[part.instrument]
        softer = self.rules["solo_strings"]["db"] + 20 * float(np.log10(strength))
        info = {**section["solo"], "level": section["level"] + softer, "step": section["step"]}
        return Player(human.soloist(part), self.score, info, self.levels["solos"][part.instrument],
                      self.levels["strengths"], index)

    def played(self, player: Player, run: Run, label: str) -> Iterator[tuple[int, np.ndarray]]:
        stretches = player.stretches(run)
        times = np.concatenate([np.arange(start, end) for start, end in stretches]) / 1000
        notes = player.close_together(run, stretches)
        wav = self.library.play(player.patch(run), notes, player.controls(times), len(times) / 1000, label, player.bend)
        try:
            sound = wavfile.read(wav, mmap=True)[1]
            gain, first = player.gain(run, notes, sound, times), 0
            for start, end in stretches:
                last = first + end - start
                here = sound[first * RATE // 1000:last * RATE // 1000]
                if len(here):
                    yield from pieces(here, gain[first:last], start * RATE // 1000)
                first = last
        finally:
            wav.unlink()

    def played_by_musescore(self, musescore: str, longest_seconds: float) -> Iterator[tuple[int, np.ndarray]]:
        wav, gain = lacking.play(self.score_path, self.score, self.lacking, musescore, longest_seconds, self.work)
        try:
            yield from pieces(wavfile.read(wav, mmap=True)[1], np.array([gain]), round(LEAD * RATE))
        finally:
            wav.unlink()

    def write(self, target: Path, musescore: str, longest_seconds: float) -> None:
        """A WAV file that starts with the first bar. Its loudness is not set."""
        hall = Hall(self.samples)

        def seat(sounds: Iterator[tuple[int, np.ndarray]], place: list[float]) -> None:
            """One part, with all of its runs added up first: the echoes are the slow work."""
            dry: dict[int, np.ndarray] = {}
            for start, piece in sounds:
                for block in range(start // BLOCK, (start + len(piece) - 1) // BLOCK + 1):
                    first, end = block * BLOCK, min(self.samples, (block + 1) * BLOCK)
                    here = piece[max(0, first - start):max(0, end - start)]
                    if len(here):
                        whole = dry.setdefault(block, np.zeros((end - first, 2), np.float32))
                        at = max(0, start - first)
                        whole[at:at + len(here)] += here
            for block in list(dry):
                hall.add(block, dry.pop(block), place)

        with ThreadPoolExecutor(os.cpu_count()) as pool:
            jobs = []
            if self.lacking:
                jobs.append(pool.submit(seat, self.played_by_musescore(musescore, longest_seconds), lacking.SEAT))
            # file names hold only numbers, never a name from the score, which could hold "../"
            parts = [(player, [(run, f"part-{number}-{index}") for index, run in enumerate(player.plan())])
                     for number, (part, player) in enumerate(self.players)]
            for player, runs in sorted(parts, key=lambda pair: -len(pair[1])):  # the longest work first
                sounds = itertools.chain(*[self.played(player, *run) for run in runs])
                jobs.append(pool.submit(seat, sounds, player.info["seat"]))
            try:
                for job in jobs:
                    job.result()
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
        lead, fade = round(LEAD * RATE), round(FADE_SECONDS * RATE)
        whole = np.memmap(self.work / "whole.raw", np.float32, "w+", shape=(self.samples, 2))
        rumble = butter(2, LOWEST_HERTZ, "high", fs=RATE, output="sos")
        state, at = np.zeros((len(rumble), 2, 2)), 0
        for piece in hall.blocks():
            whole[at:at + len(piece)], state = sosfilt(rumble, piece, axis=0, zi=state)
            at += len(piece)
        whole[-fade:] *= (np.linspace(1, 0, fade)[:, None] ** 2).astype(np.float32)
        wavfile.write(target, RATE, whole[lead:])


def play(score: Path, target: Path, samples: Path, sampler: Path, musescore: str, longest_seconds: float) -> None:
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        Orchestra(score, samples, sampler, Path(work)).write(target, musescore, longest_seconds)
