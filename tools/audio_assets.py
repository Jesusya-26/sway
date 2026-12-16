# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#     "numpy==2.2.6",
#     "scipy==1.15.3",
#     "soundfile==0.13.1",
#     "pyloudnorm==0.1.1",
# ]
# ///

"""Prepare original voice takes offline. Raw WAV recordings remain unchanged."""

from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf
from pyloudnorm import Meter
from scipy import ndimage, signal

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "resources/score/voices"
SR = 32000
METER = Meter(SR)


def clean(samples, sr):
    """Produce a noise-reduced, loudness-normalized mono take from a multichannel recording.

    Select a single channel for strongly out-of-phase stereo. Resample before filtering and
    reject empty recordings before trimming and peak control.
    """
    # The takes include mono speech, stereo and dual mono at several sample rates.
    if samples.shape[1] == 2 and np.corrcoef(samples.T)[0, 1] < -0.6:
        x = samples[:, np.argmax(np.std(samples, axis=0))]
    else:
        x = samples.mean(axis=1)
    g = gcd(sr, SR)
    x = signal.resample_poly(x, SR // g, sr // g)
    x = signal.sosfiltfilt(signal.butter(3, [78, 11500], fs=SR, btype="bandpass", output="sos"), x)
    # Estimate a stationary noise floor per band. Smooth a shallow gain mask
    # across time and frequency to protect consonants and avoid ringing.
    freq, _, bins = signal.stft(x, SR, nperseg=1024, noverlap=768)
    power = np.abs(bins) ** 2
    floor = np.percentile(power, 14, axis=1, keepdims=True)
    mask = np.maximum(0.39, 1 - 1.6 * floor / (power + 1e-14))
    mask = ndimage.gaussian_filter(mask, (1.6, 1.3))

    # Small presence lift, softer sibilants and low-mid room resonances.
    def bell(hz, width):
        """Weight frequency bins with a Gaussian centered on the requested frequency in hertz."""
        return np.exp(-0.5 * ((freq - hz) / width) ** 2)

    eq = -1.55 * bell(270, 115) + 1.55 * bell(2500, 950) - 1.9 * bell(7100, 1750)
    _, x = signal.istft(bins * mask * 10 ** (eq[:, None] / 20), SR, nperseg=1024, noverlap=768)
    rms = np.sqrt(np.maximum(1e-12, ndimage.uniform_filter1d(x * x, round(0.044 * SR))))
    reference = np.percentile(rms, 95)
    active = np.flatnonzero(rms > reference * 0.057)
    if not len(active):
        raise ValueError("Empty recording")
    # Gentle 1.8:1 compression on the loudest syllables only.
    over = np.maximum(1, rms / (reference * 0.75))
    x *= ndimage.uniform_filter1d(over ** (-0.44), round(0.021 * SR))
    x = x[max(0, active[0] - int(0.072 * SR)) : active[-1] + int(0.14 * SR)]
    n = round(0.018 * SR)
    x[:n] *= np.linspace(0, 1, n)
    x[-2 * n :] *= np.linspace(1, 0, 2 * n)
    x *= 10 ** ((-20 - METER.integrated_loudness(x)) / 20)
    # Peak control without turning the whole take down for a single plosive.
    peak = ndimage.maximum_filter1d(abs(x), size=int(0.016 * SR))
    x *= ndimage.uniform_filter1d(0.67 / np.maximum(0.67, peak), size=int(0.011 * SR))
    return x


def prepare():
    """Convert source recordings to voice and announcer clips and measure decoded loudness."""
    OUT.mkdir(exist_ok=True, parents=True)
    levels = []
    root = ROOT / "resources/music"
    sources = sorted((root / "card_voices").glob("*.wav"))
    sources += sorted((root / "game_events").glob("*.wav"))
    for src in sources:
        if src.stem in ("loose", "win"):
            continue  # The match result names the winning village.
        samples, sr = sf.read(src, always_2d=True)
        if src.stem == "hymn":
            # Use the first sung phrase. The complete original is over a minute.
            samples = samples[round(3.68 * sr) : round(10.24 * sr)].copy()
            n = round(0.18 * sr)
            samples[-n:] *= np.linspace(1, 0, n)[:, None]
        wave = clean(samples, sr)
        folder = OUT if src.parent.name == "card_voices" else OUT.parent / "announcer"
        folder.mkdir(exist_ok=True)
        dest = folder / (src.stem + ".ogg")
        with sf.SoundFile(dest, "w", samplerate=SR, channels=1, format="OGG", subtype="VORBIS") as f:
            for i in range(0, len(wave), 8192):
                f.write(wave[i : i + 8192])
        data, _ = sf.read(dest)
        levels.append(METER.integrated_loudness(data))
        print(
            f"{src.stem:20} {len(data) / SR:.2f} s  {levels[-1]:.1f} LUFS  peak {20 * np.log10(abs(data).max()):.1f} dB"
        )
    print(f"{len(levels)} takes: {min(levels):.1f} to {max(levels):.1f} LUFS")


if __name__ == "__main__":
    prepare()
