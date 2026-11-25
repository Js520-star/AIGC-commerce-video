from pathlib import Path
import subprocess
import sys

import cv2
import imageio_ffmpeg

source, audio, output = map(Path, sys.argv[1:4])
spans = [tuple(int(value) for value in item.split(":")) for item in sys.argv[4].split(",")]
if len(spans) != 6 or any(lo >= hi for lo, hi in spans):
    raise ValueError("Expected six nonempty color intervals")
if any(left[1] > right[0] for left, right in zip(spans, spans[1:])):
    raise ValueError("Color intervals overlap or reverse")
source_video = cv2.VideoCapture(str(source))
frames = []
while True:
    read, image = source_video.read()
    if not read:
        break
    frames.append(image)
source_video.release()
if not frames or spans[0][0] < 0 or spans[-1][1] > len(frames):
    raise ValueError("Frame boundaries outside source")
height, width = frames[0].shape[:2]
temporary = output.with_name(output.stem + ".part.mp4")
if output.exists() or temporary.exists():
    raise FileExistsError(output)
process = subprocess.Popen([
    imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-v", "error", "-nostdin", "-n",
    "-f", "rawvideo", "-pix_fmt", "bgr24", "-video_size", f"{width}x{height}",
    "-framerate", "30", "-i", "-", "-i", str(audio),
    "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-crf", "16", "-preset", "medium",
    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
    "-t", "3.6", str(temporary)
], stdin=subprocess.PIPE)
used = []
try:
    for low, high in spans:
        allowed = range(low, high)
        if not allowed:
            raise ValueError(f"No stable color samples in {low}..{high}")
        selected = [allowed[round(i * (len(allowed) - 1) / 17)] for i in range(18)]
        used.append([selected[0], selected[-1], len(set(selected))])
        for index in selected:
            process.stdin.write(frames[index].tobytes())
finally:
    process.stdin.close()
if process.wait():
    raise RuntimeError("Encoding aligned clip failed")
temporary.rename(output)
print({"sampled_frame_spans": used, "output_color_boundaries_frames": [0,18,36,54,72,90,108]})
