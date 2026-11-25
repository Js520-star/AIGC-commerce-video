from pathlib import Path
import subprocess
import sys
import wave

import imageio_ffmpeg
import numpy as np

folder = Path(sys.argv[1])
sample_rate = 48000
step = 28800
mix = np.zeros(step * 6, np.float32)
for i, word in enumerate(("one", "two", "three", "four", "five", "six")):
    clip = subprocess.check_output([
        imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(folder / (word + ".wav")),
        "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "-"
    ])
    voice = np.frombuffer(clip, dtype="<f4")
    active = np.flatnonzero(np.abs(voice) > 0.004)
    if not active.size:
        raise RuntimeError("Silent count: " + word)
    voice = voice[max(0, active[0] - 1200):min(len(voice), active[-1] + 1600)].copy()
    voice = voice[:step - 1800]
    fade = min(180, len(voice) // 2)
    voice[:fade] *= np.linspace(0, 1, fade)
    voice[-fade:] *= np.linspace(1, 0, fade)
    voice *= 0.58 / max(np.max(np.abs(voice)), 1e-5)
    start = i * step
    lead = 700
    mix[start + lead:start + lead + len(voice)] += voice
    t = np.arange(6000) / sample_rate
    click = (np.sin(2 * np.pi * 125 * t) * np.exp(-t * 39) * 0.16 +
             np.sin(2 * np.pi * 955 * t) * np.exp(-t * 150) * 0.045)
    mix[start:start + len(t)] += click
with wave.open(str(folder / "英文一到六_每拍0.60秒_v002.wav"), "wb") as out:
    out.setnchannels(1)
    out.setsampwidth(2)
    out.setframerate(sample_rate)
    out.writeframes(np.clip(mix * 32767, -32768, 32767).astype("<i2").tobytes())
