# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#     "numpy==2.2.6",
#     "scipy==1.15.3",
#     "soundfile==0.13.1",
#     "pyloudnorm==0.1.1",
# ]
# ///

"""Offline score and foley synthesis for SWAY. Nothing here runs in the client."""

import math
from pathlib import Path

import numpy as np
import soundfile as sf
from pyloudnorm import Meter
from scipy import signal

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "resources/score"
SR = 32000
TWO_PI = 2 * np.pi
rng = np.random.default_rng(2022)
meter = Meter(SR)


def timebase(length):
    """Return sample timestamps in seconds for the requested clip duration."""
    return np.arange(round(length * SR)) / SR


def hz(note):
    """Convert a MIDI note number to frequency in hertz using the concert pitch reference."""
    return 440 * 2 ** ((note - 69) / 12)


def band(t, lo, hi):
    """Generate noise limited to the requested frequency interval for the supplied time grid."""
    sos = signal.butter(2, [lo, hi], fs=SR, btype="bandpass", output="sos")
    out = signal.sosfilt(sos, rng.normal(size=len(t)))
    return out / np.std(out)


def envelope(t, up, down):
    """Shape the start and end of a clip with separate attack and release durations."""
    return (
        np.sin(np.minimum(1, t / up) * np.pi * 0.5) ** 2
        * np.sin(np.minimum(1, t[::-1] / down) * np.pi * 0.5) ** 2
    )


def string(note, decay=1.0, muted=False):
    """Two detuned partial sets, a pliable bridge and a quiet plectrum scrape."""
    t = timebase(3.55 * decay)
    freq = hz(note)
    p = TWO_PI * freq * (t + 0.0011 * (1 - np.exp(-21 * t)))
    y = np.zeros_like(t)
    start = rng.uniform(0.19, 0.28)
    for h in range(1, 11):
        phase = p * h * (1 + 0.000079 * h * h)
        strength = math.sin(np.pi * h * start) / h**1.14
        if muted:
            strength /= h
        y += (
            strength
            * (np.sin(phase) + 0.44 * np.sin(phase * 1.00175))
            * np.exp(-(1.58 + 0.52 * h) * t / decay)
        )
    y += 0.043 * band(t, 1350, 4300) * np.exp(-112 * t)
    return y * envelope(t, 0.003, 0.15)


def reed(note, length, bend):
    """Synthesize a sustained reed note with a pitch bend, breath noise and vibrato."""
    t = timebase(length)
    air = band(t, 640, 3900)
    breath = band(t, 3, 14)
    v = 1 + 0.0035 * np.sin(TWO_PI * 4.85 * t) * np.minimum(1, t * 1.75) + 0.00085 * breath
    v += bend * np.exp(-t * 15) - 0.008 * np.exp(-t[::-1] * 10)
    phase = np.cumsum(v * hz(note) * (TWO_PI / SR))
    tone = (
        np.sin(phase)
        + 0.18 * np.sin(2 * phase + 0.3)
        + 0.095 * np.sin(3 * phase + 0.18 * breath)
        + 0.035 * np.sin(4 * phase)
    )
    sound = tone * envelope(t, 0.14, 0.27) * (0.79 + 0.055 * breath)
    return sound + (0.078 + 0.13 * np.exp(-t * 13)) * air * envelope(t, 0.049, 0.21)


def strings(note, length, offset):
    """Layer detuned string voices with a shared pitch offset measured in cents."""
    t = timebase(length)
    y = np.zeros_like(t)
    for cents in (-7, 0, 6):
        w = hz(note) * 2 ** ((cents + offset) / 1200)
        ph = TWO_PI * w * t + rng.uniform(0, TWO_PI) + 0.22 * np.sin(t * rng.uniform(2, 5))
        y += np.sin(ph) + 0.25 * np.sin(2 * ph) + 0.15 * np.sin(3 * ph) + 0.05 * np.sin(5 * ph)
    return (y + 0.064 * band(t, 160, 1030)) * envelope(t, 1.9, 2.4) * 0.52


def gong(note, length=6):
    """Combine decaying inharmonic partials into a resonant metallic note."""
    t = timebase(length)
    phase = TWO_PI * hz(note) * t
    y = np.zeros_like(t)
    for mult, weight in [(1, 0.69), (1.003, 0.37), (2.71, 0.19), (4.33, 0.08), (5.17, 0.06)]:
        y += weight * np.sin(phase * mult) * np.exp(-t * (0.39 + mult * 0.38) * 6 / length)
    return y * envelope(t, 0.008, 0.38)


def drum(freq=73, tail=1):
    """Generate a percussion transient with the requested starting frequency and decay."""
    t = timebase(tail * 1.7)
    p = TWO_PI * (freq * t + 1.23 * (1 - np.exp(-t * 18)))
    y = (np.sin(p) + 0.42 * np.sin(1.48 * p) + 0.24 * np.sin(2.07 * p)) * np.exp(-t * 5.7 / tail)
    y += 0.34 * band(t, 120, 670) * np.exp(-t * 18 / tail) + 0.14 * band(t, 700, 3600) * np.exp(-t * 83)
    return y * envelope(t, 0.002, 0.095)


def room(x, seconds, wet):
    """Convolve the wrapped tail as well, so the decay carries across the loop."""
    t = timebase(seconds)
    impulse = band(t, 157, 5750) * np.exp(-6.3 * t / seconds) * envelope(t, 0.037, 0.2)
    impulse[: round(0.017 * SR)] = 0
    impulse /= np.linalg.norm(impulse)
    y = signal.oaconvolve(x.astype("float32"), impulse.astype("float32"))
    y[: len(impulse) - 1] += y[len(x) :]
    return x + y[: len(x)] * wet


def place(bus, offset, clip, gain, pan):
    """Mix a clip into the stereo loop at a time offset with independent gain and pan."""
    start = round(offset * SR) % len(bus)
    n = min(len(clip), len(bus) - start)
    for i, side in enumerate((-1, 1)):
        level = gain * math.sqrt((1 + side * pan) * 0.5)
        bus[start : start + n, i] += clip[:n] * level
        if n < len(clip):
            bus[: len(clip) - n, i] += clip[n:] * level


def master(path, bus, target, peak=0.77):
    """Normalize the mix for the target loudness and bound the peak before writing the track."""
    bus = bus.astype("float64")
    level = meter.integrated_loudness(bus)
    bus *= 10 ** ((target - level) / 20)
    bus = peak * np.tanh(bus / peak)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sf.SoundFile(
        path, "w", samplerate=SR, channels=1 if bus.ndim == 1 else 2, format="OGG", subtype="VORBIS"
    ) as f:
        for i in range(0, len(bus), 8192):
            f.write(bus[i : i + 8192])
    print(
        path.name,
        round(len(bus) / SR, 2),
        round(meter.integrated_loudness(bus), 2),
        round(20 * np.log10(abs(bus).max()), 2),
        flush=True,
    )


# The same three-note descending figure returns in the two arrangements.
MOTIFS = [
    [(0, 62), (1.5, 65), (2, 63), (3, 62), (6, 57), (7.5, 53), (10, 57), (11, 58), (14, 53)],
    [(0, 50), (1, 57), (3.5, 62), (4, 63), (5, 62), (8, 58), (9.5, 57), (10.5, 53), (13, 51)],
    [(0, 58), (1.5, 62), (2.5, 65), (4, 69), (5.5, 70), (6, 69), (8, 65), (10, 63), (12, 62), (15, 57)],
    [(0, 53), (2, 57), (3, 62), (5, 65), (5.5, 63), (7, 62), (9, 60), (11, 57), (14, 50)],
]


def compose(match):
    """Arrange and render the menu or match loop with its own instrumentation and tempo."""
    global rng
    rng = np.random.default_rng(836 if match else 822)
    beat = 60 / (82 if match else 66)
    bus = np.zeros((round(beat * 128 * SR), 2), np.float32)
    # Open, suspended sonorities. Lower pedal anchors the more rhythmic game cue.
    chords = [
        (38, 45, 53),
        (34, 41, 50),
        (38, 45, 50),
        (36, 43, 51),
        (31, 38, 46),
        (34, 41, 53),
        (33, 40, 50),
        (38, 45, 53),
        (34, 41, 50),
        (36, 43, 51),
        (38, 45, 53),
        (41, 48, 57),
        (31, 38, 46),
        (34, 41, 50),
        (33, 40, 46),
        (38, 45, 50),
    ]
    for i, notes in enumerate(chords):
        base = i * 8 * beat
        for n, note in enumerate(notes):
            for side in (-1, 1):
                place(
                    bus,
                    base - 1.6,
                    strings(note, beat * 8 + 3.1, side * 3),
                    [0.105, 0.064, 0.043][n],
                    side * (0.21 + 0.25 * n),
                )
        if i % 4 == 0:
            place(bus, base + 0.04, gong(50 if i % 8 else 45, 7), 0.20, 0.47)
        if i % 2 == 0 or match:
            place(bus, base, drum(62, 1.28), 0.38 if match else 0.24, 0)
        if match:
            for step, pitch, volume in [
                (1.75, 105, 0.085),
                (2.5, 78, 0.22),
                (4, 73, 0.28),
                (5.5, 105, 0.16),
                (6, 82, 0.18),
                (7.5, 89, 0.1),
            ]:
                if i % 4 == 3 and step >= 5:
                    continue
                if i in (0, 8, 15) and step < 4:
                    continue
                place(
                    bus,
                    base + step * beat + rng.uniform(-0.015, 0.015),
                    drum(pitch, 0.61),
                    volume,
                    rng.uniform(-0.42, 0.42),
                )
            for step, n in enumerate([0, 1, 0, 2, 1, 0, 1, 2]):
                if (i + step) % 5 == 0 or i in (7, 15):
                    continue
                place(
                    bus,
                    base + step * beat + 0.02,
                    string(notes[n] + 12, 0.62, True),
                    0.235 if step % 2 == 0 else 0.155,
                    -0.33,
                )
    for i, variation in enumerate([0, 1, 2, 3, 2, 0, 1, 3] if not match else [1, 0, 3, 2, 0, 2, 3, 1]):
        start = 16 * i * beat
        for j, (step, note) in enumerate(MOTIFS[variation]):
            if i in (1, 5, 7) and j in (2, 3, 4, 5):
                continue
            if match and i % 3 == 0:
                note -= 12
            gain = rng.uniform(0.33, 0.51) * (0.78 if match else 1)
            place(
                bus,
                start + step * beat + rng.uniform(0, 0.026),
                string(note, 1.14 if not match else 0.84),
                gain,
                -0.29,
            )
            if j in (0, 4, 7):
                place(bus, start + step * beat + 0.019, string(note - 12, 1.52), gain * 0.71, 0.38)
            if step in (0, 8):
                place(bus, start + step * beat + beat * 0.74, string(note + 12, 0.87), 0.070, 0.65)
        if i in (1, 3, 5, 7):
            melody = (
                [(1, 65, 2.3), (3.33, 63, 0.7), (4, 62, 2.9), (8, 57, 3.8)]
                if i in (1, 7)
                else [(0, 57, 2), (2, 62, 2.2), (4, 65, 2.5), (6.5, 63, 1.5), (8, 62, 4), (12, 57, 2)]
            )
            for j, (step, pitch, dur) in enumerate(melody):
                place(
                    bus,
                    start + step * beat,
                    reed(pitch, beat * dur, -0.055 if j % 2 == 0 else 0.031),
                    0.151,
                    0.25,
                )
        if i in (0, 2, 6):
            place(bus, start + beat * 11.5, gong(74 if i == 0 else 69, 3.7), 0.068, -0.61)
    for channel in range(2):
        t = timebase(len(bus) / SR)
        air = band(t, 115, 550) * (0.011 + 0.005 * np.sin(t * 0.84)) * envelope(t, 1, 1)
        bus[:, channel] = room(bus[:, channel], 3.7 if not match else 2.85, 0.49) + air
    master(OUT / ("crossing.ogg" if match else "dusk.ogg"), bus, -21 if not match else -22)


def flypast():
    """Pitch bend and stereo movement follow each pilot through the shot."""
    bus = np.zeros((round(3.1 * SR), 2))
    noise = np.random.default_rng(42)
    for i, arrival in enumerate((1.41, 1.78, 2.14)):
        t = timebase(1.26)
        phase = TWO_PI * np.cumsum(112 + i * 7 + 6 * np.sin(t * 21) - 26 * np.tanh((t - 0.8) * 7)) / SR
        whirr = np.sin(phase) + 0.42 * np.sin(phase * 2) + 0.18 * np.sin(phase * 3)
        clip = (
            (whirr + 0.08 * noise.standard_normal(len(t)))
            * (0.64 + 0.36 * np.cos(phase / 4))
            * envelope(t, 0.6, 0.23)
        )
        n = round((arrival - 1.26) * SR)
        pan = t / 1.26
        for j, gain in enumerate((1.12 - 0.72 * pan, 0.32 + 0.77 * pan)):
            bus[n : n + len(t), j] += 0.28 * clip * gain
        b = timebase(0.895)
        crack = noise.normal(size=len(b))
        rumble = signal.sosfilt(signal.butter(3, 530, fs=SR, output="sos"), crack)
        boom = (
            rumble * 4.3 + 0.19 * crack * np.exp(-b * 20) + 0.61 * np.sin(TWO_PI * (64 - 17 * b) * b)
        ) * np.exp(-b * 6.4)
        place(bus, arrival, boom * envelope(b, 0.004, 0.22), 1 + i * 0.16, 0.31)
    master(OUT / "fx" / "flypast.ogg", bus, -26, 0.52)


def foley():
    """Short tactile cues. Shared attacks are designed to leave room for dialogue."""
    global rng
    rng = np.random.default_rng(515)

    def save(name, x, loudness):
        """Render a named effect at its intended loudness in the shared effects directory."""
        master(OUT / "fx" / (name + ".ogg"), x, loudness, 0.59)

    def paper(length, amount):
        """Shape a short noise gesture for the sound of handling cards."""
        t = timebase(length)
        return (
            envelope(t, length * 0.42, length * 0.64)
            * (0.15 * band(t, 440, 1350) + 0.075 * band(t, 3800, 7600))
            * (1 + amount * np.sin(t * 129))
        )

    def wood(note, length):
        """Render a pitched wooden impact for use as a layer in a game effect."""
        t = timebase(length)
        p = TWO_PI * hz(note) * t
        y = np.sin(p) + 0.44 * np.sin(p * 1.67) + 0.17 * np.sin(p * 3.23) + 0.41 * band(t, 760, 3310)
        return envelope(t, 0.001, 0.02) * y * np.exp(-t * 7 / length)

    def mix(*layers):
        """Sum overlapping sound layers into a buffer long enough for the final decay."""
        x = np.zeros(round(SR * max(s + len(v) / SR for s, v, _ in layers)) + int(SR * 0.46))
        for t, v, gain in layers:
            start = round(SR * t)
            x[start : start + len(v)] += v * gain
        return room(x, 0.45, 0.17)

    save("select", mix((0, wood(70, 0.118), 0.88), (0.017, string(74, 0.2, True), 0.085)), -35)
    save("tick", mix((0, wood(76, 0.108), 0.63), (0.025, wood(69, 0.08), 0.2)), -32)
    save(
        "move",
        mix((0, paper(0.237, 0.24), 0.83), (0.159, wood(60, 0.21), 0.49), (0.158, drum(127, 0.19), 0.16)),
        -31,
    )
    save(
        "sweep",
        mix((0, paper(0.4, 0.014), 1), (0.26, drum(93, 0.615), 0.34), (0.276, wood(65, 0.16), 0.32)),
        -26,
    )
    save(
        "reply",
        mix((0, paper(0.34, 0.14), 0.75), (0.219, drum(117, 0.495), 0.42), (0.234, wood(58, 0.14), 0.32)),
        -28,
    )
    save("dodge", mix((0, paper(0.37, 0.1), 0.85)), -31)
    save(
        "reveal",
        mix((0, paper(0.35, 0.68), 0.85), (0.16, string(62, 0.57), 0.47), (0.32, string(69, 0.49), 0.31)),
        -29,
    )
    save(
        "heal",
        mix((0, string(65, 0.49), 0.25), (0.19, gong(74, 1.64), 0.13), (0.36, gong(81, 1.25), 0.064)),
        -30,
    )
    save(
        "council",
        mix((0, paper(0.53, 0.69), 0.38), (0.175, drum(89, 0.63), 0.18), (0.21, gong(62, 2.4), 0.15)),
        -28,
    )
    save(
        "start",
        mix((0, drum(61, 1.45), 0.61), (0.18, string(50, 0.87), 0.42), (0.33, string(57, 1.13), 0.27)),
        -28,
    )
    save(
        "end",
        mix(
            (0, drum(68, 1.18), 0.61),
            (0.12, string(50, 1), 0.56),
            (0.31, string(57, 0.95), 0.39),
            (0.55, gong(62, 3.8), 0.19),
        ),
        -27,
    )


if __name__ == "__main__":
    compose(False)
    compose(True)
    foley()
    flypast()
