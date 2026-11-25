"""File-only NumPy log-Mel features for the existing local GrowASR model.

Input: mono 16 kHz little-endian float32 PCM from FFmpeg. No capture devices.
Uses 25 ms / 10 ms, Kaldi-style DC removal, pre-emphasis and Povey window.
Output is a feature file, never audio returned to the conversation.
"""
import argparse
import json
from pathlib import Path
import numpy as np

p = argparse.ArgumentParser()
p.add_argument("pcm", type=Path)
p.add_argument("output", type=Path)
a = p.parse_args()
if a.output.exists():
    raise FileExistsError(a.output)
x = np.fromfile(a.pcm, dtype="<f4").astype(np.float64) * 32768.0
if len(x) < 400:
    raise ValueError("insufficient file samples")
frames = np.lib.stride_tricks.sliding_window_view(x, 400)[::160].copy()
frames -= frames.mean(axis=1, keepdims=True)
frames[:, 1:] -= 0.97 * frames[:, :-1].copy()
frames[:, 0] *= 0.03
frames *= (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
power = np.abs(np.fft.rfft(frames, n=512, axis=1)) ** 2
mel = lambda hz: 1127.0 * np.log1p(hz / 700.0)
edges = np.linspace(mel(20.0), mel(8000.0), 82)
bins = mel(np.arange(257) * 16000.0 / 512)
weights = np.maximum(0, np.minimum(
    (bins[None, :] - edges[:-2, None]) / (edges[1:-1, None] - edges[:-2, None]),
    (edges[2:, None] - bins[None, :]) / (edges[2:, None] - edges[1:-1, None]),
))
features = np.log(np.maximum(power @ weights.T, np.finfo(np.float32).eps)).astype("<f4")
features.tofile(a.output)
meta = {"frames": len(features), "bins": 80, "sample_rate": 16000,
        "audio_seconds": len(x)/16000, "implementation": "NumPy Kaldi-style, unverified approximation",
        "rms_dbfs": float(20*np.log10(max(np.sqrt(np.mean((x/32768)**2)), 1e-12)))}
a.output.with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
print(json.dumps(meta))
