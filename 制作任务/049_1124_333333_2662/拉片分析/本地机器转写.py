import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np

local = Path(os.environ["LOCALAPPDATA"])
runtime = local / "AIGCCommerceReplica"
sys.path[:0] = [
    str(runtime / "018_audio_runtime"),
    str(runtime / "audio-review-002" / "deps-v001"),
]
import onnxruntime as ort

ffmpeg = local / "JianyingPro" / "Apps" / "11.8.0.14778" / "ffmpeg.exe"
assets = (
    local
    / "JianyingPro"
    / "User Data"
    / "SupplysStore"
    / "local-asr-supplies"
    / "FC26FB2E-376B-4620-A11D-9011F3E517F2"
)
input_file, output_file = map(Path, sys.argv[1:])
pcm = subprocess.check_output([
    str(ffmpeg), "-nostdin", "-v", "error", "-i", str(input_file),
    "-map", "0:a:0", "-ar", "16000", "-ac", "1", "-f", "s16le", "pipe:1",
])
samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
frame_length, hop, fft_length = 400, 160, 512
frames = np.lib.stride_tricks.sliding_window_view(samples, frame_length)[::hop].copy()
frames -= frames.mean(axis=1, keepdims=True)
frames[:, 1:] -= 0.97 * frames[:, :-1]
frames[:, 0] *= 0.03
frames *= np.hanning(frame_length) ** 0.85
power = np.abs(np.fft.rfft(frames, n=fft_length, axis=1)) ** 2
def mel(frequencies):
    return 1127.0 * np.log1p(frequencies / 700.0)
bins = mel(np.arange(fft_length // 2 + 1) * 16000.0 / fft_length)
edges = np.linspace(mel(20.0), mel(8000.0), 82)
lower = (bins[None] - edges[:-2, None]) / (edges[1:-1, None] - edges[:-2, None])
upper = (edges[2:, None] - bins[None]) / (edges[2:, None] - edges[1:-1, None])
bank = np.maximum(0.0, np.minimum(lower, upper))
features = np.log(np.maximum(power @ bank.T, np.finfo(np.float32).eps))
config = ort.SessionOptions()
config.intra_op_num_threads = 3
config.inter_op_num_threads = 1
config.log_severity_level = 3
encoder = ort.InferenceSession(
    str(assets / "asr-model-encoder.onnx"),
    sess_options=config, providers=["CPUExecutionProvider"],
)
scores, lengths = encoder.run(
    ["ctc_probs", "out_lens"],
    {"speech": features[None].astype(np.float32),
     "speech_lengths": np.array([len(features)], dtype=np.int32)},
)
vocabulary = {}
for line in (assets / "asr-model-token.txt").read_text(encoding="utf-8-sig").splitlines():
    token, token_id = line.rsplit(maxsplit=1)
    vocabulary[int(token_id)] = token
tokens = []
previous = None
for i, value in enumerate(scores[0, :int(lengths[0])].argmax(axis=1)):
    if value > 4 and value != previous:
        tokens.append({"token": vocabulary[int(value)], "timeApproxSeconds": round(0.04 * i, 3)})
    previous = value
result = {
    "method": "本地 GrowASR ONNX / NumPy Mel 滤波，近似词元时间",
    "humanListening": False,
    "text": "".join(item["token"] for item in tokens),
    "tokens": tokens,
}
with output_file.open("x", encoding="utf-8") as output:
    json.dump(result, output, ensure_ascii=False, indent=2)
print(result["text"])
