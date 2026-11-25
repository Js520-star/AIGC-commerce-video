import json
import os
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
import numpy as np
import onnxruntime as ort

asr_dir = Path(os.environ["REPLICA9_ASR"])
raw = subprocess.check_output(
    [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", sys.argv[1],
     "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"]
)
samples = np.frombuffer(raw, dtype="<f4") * 32768
window_size, hop, nfft, bands = 400, 160, 512, 80
frames = np.lib.stride_tricks.sliding_window_view(samples, window_size)[::hop].copy()
frames -= frames.mean(axis=1, keepdims=True)
frames[:, 1:] -= 0.97 * frames[:, :-1].copy()
frames[:, 0] *= 0.03
frames *= np.hanning(window_size) ** 0.85
spectrum = np.abs(np.fft.rfft(frames, n=nfft)) ** 2
mel = lambda hz: 1127.0 * np.log1p(hz / 700.0)
borders = np.linspace(mel(20), mel(8000), bands + 2)
bins = mel(np.arange(nfft // 2 + 1) * 16000 / nfft)
weights = np.maximum(0, np.minimum(
    (bins[:, None] - borders[:-2]) / (borders[1:-1] - borders[:-2]),
    (borders[2:] - bins[:, None]) / (borders[2:] - borders[1:-1])
))
features = np.log(np.maximum(spectrum @ weights, np.finfo(np.float32).eps)).astype(np.float32)
options = ort.SessionOptions()
options.intra_op_num_threads = 4
options.inter_op_num_threads = 1
model = ort.InferenceSession(str(asr_dir / "asr-model-encoder.onnx"), options, providers=["CPUExecutionProvider"])
inputs = model.get_inputs()
feed = {inputs[0].name: features[None], inputs[1].name: np.array([len(features)], dtype=np.int32)}
logits, lengths, *_ = model.run(None, feed)
labels = {}
for line in (asr_dir / "asr-model-token.txt").read_text(encoding="utf-8").splitlines():
    pieces = line.rsplit(" ", 1)
    if len(pieces) == 2 and pieces[1].isdigit():
        labels[int(pieces[1])] = pieces[0]
decoded = np.argmax(logits[0], axis=-1)[:int(np.asarray(lengths).flat[0])]
tokens = []
previous = None
for index, label in enumerate(decoded):
    if label != previous and label != 0:
        text = labels.get(int(label), "")
        if text and not text.startswith("<"):
            tokens.append({"approx_s": round(index * 0.04, 2), "text": text.replace("▁", " ")})
    previous = label
result = {"method": "GrowASR v2 CTC, local CPU, approximate timestamps, machine evidence only",
          "text": "".join(t["text"] for t in tokens), "tokens": tokens}
Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
