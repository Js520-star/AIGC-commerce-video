import json
from pathlib import Path
import subprocess
import sys

import cv2
import imageio_ffmpeg
import numpy as np


def read_frames(path):
    cap = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(frame)
    cap.release()
    return frames


def motion_fractions(frames):
    gray = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (240, 426)) for f in frames]
    differences = [float(np.mean(cv2.absdiff(a, b))) for a, b in zip(gray, gray[1:])]
    return {
        "count": len(gray),
        "near_repeats_inside_color": int(sum(v < 0.12 for i, v in enumerate(differences, 1) if i % 18)),
        "median_inside_color": float(np.median([v for i, v in enumerate(differences, 1) if i % 18])),
    }


def main():
    source, previous, output = map(Path, sys.argv[1:4])
    spans = json.loads(sys.argv[4])
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    cv2.setNumThreads(2)
    frames = read_frames(source)
    if len(frames) != 150 or len(spans) != 6:
        raise ValueError("Expected the verified 150-frame original and 6 color spans")
    old = read_frames(previous)
    if len(old) != 108:
        raise ValueError("Expected the verified original 108-frame six-beat edit")
    h, w = frames[0].shape[:2]
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    grid = np.stack((xx, yy), axis=-1)
    opt = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)

    def flow(a, b):
        flow_small = opt.calc(a, b, None)
        return cv2.resize(flow_small, (w, h), interpolation=cv2.INTER_LINEAR) * 2

    result = []
    for lo, hi in spans:
        if not 0 <= lo < hi <= len(frames):
            raise ValueError((lo, hi))
        segment = frames[lo:hi]
        gray = [cv2.resize(cv2.cvtColor(x, cv2.COLOR_BGR2GRAY), (w // 2, h // 2)) for x in segment]
        cache = {}
        for t in np.linspace(0, len(segment) - 1, 18):
            k = int(t)
            f = float(t - k)
            if f < 1e-5:
                result.append(segment[k])
                continue
            if k not in cache:
                cache[k] = (flow(gray[k], gray[k + 1]), flow(gray[k + 1], gray[k]))
            forward, backward = cache[k]
            a = cv2.remap(segment[k], grid - forward * f, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
            b = cv2.remap(segment[k + 1], grid - backward * (1 - f), None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
            result.append(cv2.addWeighted(a, 1 - f, b, f, 0))

    tmp = output.with_name(output.stem + ".part.mp4")
    if output.exists() or tmp.exists():
        raise FileExistsError(output)
    subprocess.run([
        ffmpeg, "-v", "error", "-n", "-f", "rawvideo", "-pix_fmt", "bgr24",
        "-video_size", f"{w}x{h}", "-framerate", "30", "-i", "-", "-i", str(previous),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-crf", "16", "-preset", "medium",
        "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(tmp),
    ], input=b"".join(frame.tobytes() for frame in result), check=True)
    new = read_frames(tmp)
    if len(new) != 108:
        raise RuntimeError("Output frame count changed")
    for i in range(0, 108, 18):
        if np.mean(cv2.absdiff(old[i], new[i])) > 2.0:
            raise RuntimeError(f"Color cut shifted at frame {i}")
    print(json.dumps({"old": motion_fractions(old), "new": motion_fractions(new),
                      "cut_frames": list(range(0, 108, 18)), "audio_copy": True}))
    tmp.rename(output)


if __name__ == "__main__":
    main()
