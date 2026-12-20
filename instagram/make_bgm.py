"""リールの BGM を自作する（著作権の心配が無いように、外から曲を持ってこない）。

使い方: python make_bgm.py out/bgm_lofi.wav [秒数]
落ち着いたピアノ風の和音（Am → F → C → G）と、うすいパッドの繰り返し。テンポ76。
無音のリールは公式に「見られにくくする」対象なので、音は必ず入れる（保管庫 Instagram設計.md）。
"""
import sys
import wave
from pathlib import Path

import numpy as np

SR = 44100
BPM = 76
BEAT = 60 / BPM
rng = np.random.default_rng(7)


def midi_hz(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def piano(freq, dur):
    t = np.arange(int(SR * dur)) / SR
    env = np.exp(-t * 2.2) * (1 - np.exp(-t * 300))
    tone = sum(a * np.sin(2 * np.pi * freq * k * t) for k, a in ((1, 1.0), (2, 0.35), (3, 0.12), (4, 0.05)))
    return tone * env


def pad(freqs, dur):
    t = np.arange(int(SR * dur)) / SR
    sig = np.zeros_like(t)
    for f in freqs:
        for det in (-0.004, 0.0, 0.004):
            sig += np.sin(2 * np.pi * f * (1 + det) * t)
    env = np.minimum(1, t / 0.8) * np.minimum(1, (dur - t) / 0.8)
    return sig * env / (len(freqs) * 3)


def lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def reverb(x, seconds=2.2, mix=0.28):
    n = int(SR * seconds)
    ir = rng.standard_normal(n) * np.exp(-np.arange(n) / (SR * seconds / 6))
    ir /= np.sqrt(np.sum(ir ** 2))
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    wet = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    return (1 - mix) * x + mix * wet


def main(out_path, seconds=32.0):
    # Am, F, C, G（低い根音＋和音）
    chords = [(45, [57, 60, 64]), (41, [57, 60, 65]), (48, [55, 60, 64]), (43, [55, 59, 62])]
    bar = BEAT * 4
    total = int(SR * seconds)
    left = np.zeros(total + SR * 8)
    right = np.zeros_like(left)
    t0, i = 0.0, 0
    while t0 < seconds:
        root, notes = chords[i % 4]
        start = int(t0 * SR)
        p = pad([midi_hz(n) for n in notes], bar) * 0.35
        left[start:start + len(p)] += p
        right[start:start + len(p)] += p
        b = piano(midi_hz(root), bar) * 0.5
        left[start:start + len(b)] += b
        right[start:start + len(b)] += b
        # 和音を1拍ずつ少しずらして弾く（分散和音）
        for k, n in enumerate(notes + [notes[1]]):
            s = start + int(k * BEAT * SR)
            nn = piano(midi_hz(n + 12), BEAT * 2.5) * 0.28
            pan = 0.35 + 0.1 * k
            left[s:s + len(nn)] += nn * (1 - pan)
            right[s:s + len(nn)] += nn * pan
        t0 += bar
        i += 1
    mono_low = lowpass((left + right) / 2, 2600)
    left = reverb(0.5 * left + 0.5 * mono_low)
    right = reverb(0.5 * right + 0.5 * mono_low)
    st = np.stack([left[:total], right[:total]], axis=1)
    fade = int(SR * 1.5)
    st[:fade] *= np.linspace(0, 1, fade)[:, None]
    st[-fade:] *= np.linspace(1, 0, fade)[:, None]
    st *= 0.7 / np.max(np.abs(st))
    pcm = (st * 32767).astype(np.int16)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"{out_path}  {seconds}秒")


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 32.0)
