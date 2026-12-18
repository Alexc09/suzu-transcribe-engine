"""How loud a sound is, for each of its milliseconds."""
import numpy as np
from scipy.signal import lfilter

RATE = 44100
EDGES = np.round(np.arange(1001) * RATE / 1000).astype(int)  # 44.1 samples each, so a fixed step would drift


def decibels(power) -> np.ndarray:
    return 10 * np.log10(np.maximum(power, 1e-12))


def powers(sound: np.ndarray) -> np.ndarray:
    """The power of each millisecond. In pieces of a second, so that a long sound does not fill the memory."""
    found = []
    for start in range(0, len(sound), RATE):
        piece = np.asarray(sound[start:start + RATE])
        if not piece.any():
            found.append(np.zeros(1000))
            continue
        power = np.square(piece, dtype=np.float32) / (1 << 30 if piece.dtype.kind == "i" else 1)
        if power.ndim == 2:
            power = power.sum(axis=1)
        power = np.pad(power, (0, RATE - len(power)))
        found.append(np.add.reduceat(power, EDGES[:-1], dtype=np.float64) / np.diff(EDGES))
    return np.concatenate(found)[:len(sound) * 1000 // RATE] if found else np.zeros(0)


def smooth(power: np.ndarray, milliseconds: int) -> np.ndarray:
    """The mean over a window around each millisecond."""
    sums, half = np.concatenate([[0], np.cumsum(power)]), milliseconds // 2
    places = np.arange(len(power))
    low, high = np.maximum(0, places - half), np.minimum(len(power), places + half + 1)
    return np.maximum(0, sums[high] - sums[low]) / (high - low)


def weighted(sound: np.ndarray) -> np.ndarray:
    """As ears weigh it: the K weighting of ITU-R BS.1770."""
    k = np.tan(np.pi * 1681.97 / RATE)
    high, band, q = 10 ** (3.99984 / 20), 10 ** (3.99984 / 20 * 0.4996667), 0.7071752
    a0 = 1 + k / q + k * k
    sound = lfilter([(high + band * k / q + k * k) / a0, 2 * (k * k - high) / a0, (high - band * k / q + k * k) / a0],
                    [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0], sound, axis=0)
    k, q = np.tan(np.pi * 38.1355 / RATE), 0.5003270
    a0 = 1 + k / q + k * k
    return lfilter([1, -2, 1], [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0], sound, axis=0)
