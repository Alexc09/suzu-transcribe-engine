"""One concert hall for all instruments, computed here: no recording of a real hall, so nothing to license.

The first 0.1 s are the mirror images of the player in the walls of a box (the image source method), so every seat on
the stage sounds from its own place and depth. The rest is noise that dies away faster the higher it is.
"""
import threading

import numpy as np
from scipy.fft import irfft, rfft
from scipy.signal import butter, sosfilt

from .loudness import RATE

WIDTH, BACK_WALL, FAR_WALL, HEIGHT = 24.0, 17.0, -29.0, 16.0  # metres; the stage front is at 0, the listener at -9
LISTENER = np.array([0.0, -9.0, 3.5])
KEPT = 0.78  # of the sound pressure at each wall
EARLY_SECONDS, EARLY_LEVEL = 0.1, 0.55
DECAY_SECONDS = {125: 2.3, 250: 2.2, 500: 2.0, 1000: 1.9, 2000: 1.6, 4000: 1.2, 8000: 0.7}  # to fall by 60 dB
LATE_SECONDS = 2.6
LATE_DB, LATE_DB_PER_METRE = -5.5, 0.2  # against the direct sound; more for players at the back
SIDE = 0.4  # how much of the width inside a recording is kept
BLOCK = 20 * RATE
FOURIER = 1 << 20  # a block and everything that the hall adds behind it


def _pan(x: float, y: float) -> tuple[float, float]:
    place = np.clip(x / np.hypot(x, y - LISTENER[1]) / 0.75, -0.9, 0.9)
    angle = (place + 1) * np.pi / 4
    return np.cos(angle) * np.sqrt(2), np.sin(angle) * np.sqrt(2)


def _early(seat: list[float]) -> np.ndarray:
    """What the two ears get after one click at this seat; the direct sound is at 0, so nobody plays late."""
    x, y, z = seat[0], seat[1], 1.2
    direct = np.linalg.norm(np.array([x, y, z]) - LISTENER)
    by_order: dict[int, np.ndarray] = {}
    for i in range(-2, 3):
        for j in range(-2, 3):
            for k in range(-2, 3):
                order = abs(i) + abs(j) + abs(k)
                if not 0 < order <= 4:
                    continue
                place = np.array([i * WIDTH + (-1) ** i * x,
                                  _mirror(y, j, FAR_WALL, BACK_WALL), _mirror(z, k, 0.0, HEIGHT)])
                far = np.linalg.norm(place - LISTENER)
                late = round((far - direct) / 343 * RATE)
                if not 0 < late < EARLY_SECONDS * RATE:
                    continue
                response = by_order.setdefault(order, np.zeros((round(EARLY_SECONDS * RATE) + 400, 2)))
                response[late] += np.array(_pan(place[0], place[1])) * EARLY_LEVEL * direct / far * KEPT ** order
    total = np.zeros((round(EARLY_SECONDS * RATE) + 400, 2))
    for order, response in by_order.items():
        total += sosfilt(butter(1, 9000 / order, fs=RATE, output="sos"), response, axis=0)
    total[0] += _pan(x, y)
    return total


def _mirror(place: float, times: int, low: float, high: float) -> float:
    return 2 * (high - low) * (times // 2) + (place if times % 2 == 0 else 2 * high - place)


def _late(seed: int = 5) -> np.ndarray:
    noise = np.random.default_rng(seed).standard_normal((round(LATE_SECONDS * RATE), 2))
    time = np.arange(len(noise))[:, None] / RATE
    total = np.zeros_like(noise)
    for middle, decay in DECAY_SECONDS.items():
        band = sosfilt(butter(2, [middle / np.sqrt(2), min(middle * np.sqrt(2), RATE * 0.45)], "band", fs=RATE,
                              output="sos"), noise, axis=0)
        total += band * 10 ** (-3 * time / decay)
    total *= np.clip((time - 0.02) / 0.07, 0, 1) * np.minimum(1, 10 * (LATE_SECONDS - time))
    return total / np.sqrt((total ** 2).sum(axis=0))


class Hall:
    """Adds up everything that is played, block by block and as a spectrum: the echoes of a block are then one product."""

    def __init__(self, samples: int):
        self.samples = samples
        blocks = -(-samples // BLOCK)
        self.heard: list[np.ndarray | None] = [None] * blocks  # for each block the spectra of the two ears
        self.side = np.zeros(samples, np.float32)  # left minus right inside the recordings; it has no echoes
        self.late, self.seats = _late(), {}
        self.lock = threading.Lock()

    def _response(self, seat: list[float]) -> np.ndarray:
        with self.lock:
            if tuple(seat) not in self.seats:
                total = self.late * 10 ** ((LATE_DB + LATE_DB_PER_METRE * seat[1]) / 20)
                early = _early(seat)
                total[:len(early)] += early
                self.seats[tuple(seat)] = rfft(total.T.astype(np.float32), FOURIER)
            return self.seats[tuple(seat)]

    def add(self, block: int, dry: np.ndarray, seat: list[float]) -> None:
        """One block of stereo sound from somebody on this seat."""
        heard = rfft(dry.mean(axis=1), FOURIER) * self._response(seat)
        side = (dry[:, 0] - dry[:, 1]) / 2 * SIDE
        with self.lock:
            self.side[block * BLOCK:][:len(side)] += side
            if self.heard[block] is None:
                self.heard[block] = heard
            else:
                self.heard[block] += heard

    def blocks(self):
        """What the listener hears. Can be asked for only once, because it frees the memory on the way."""
        echo = np.zeros((2, FOURIER - BLOCK), np.float32)
        for block in range(len(self.heard)):
            heard, self.heard[block] = self.heard[block], None
            sound = np.zeros((2, FOURIER), np.float32) if heard is None else irfft(heard, FOURIER)
            sound[:, :echo.shape[1]] += echo
            echo = sound[:, BLOCK:].copy()
            side = self.side[block * BLOCK:(block + 1) * BLOCK]
            yield (sound[:, :BLOCK][:, :len(side)] + np.stack([side, -side])).T
