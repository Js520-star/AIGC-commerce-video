"""Local commerce adapter for the pinned video-prompt-reverse probe."""
import argparse
from bisect import bisect_left
import json
import math
from pathlib import Path
import os
import re
import shutil
import sys

UPSTREAM = Path(__file__).resolve().parents[1] / "upstream" / "a36d41e109218bb016a5cf0fbfa2ca1168628bfb" / "scripts"
sys.path.insert(0, str(UPSTREAM))
from probe_video import PTS_RE, bounded_timestamps, parse_rate, run, sha256_file


def relative(path, root):
    return Path(os.path.relpath(path, root)).as_posix()


def parse_window(value):
    try:
        start, end = map(float, value.split(".."))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use START..END in seconds") from exc
    if not math.isfinite(end) or not 0 <= start <= end:
        raise argparse.ArgumentTypeError("expected 0 <= START <= END")
    return start, end


def write_review_sheets(frames, output, root):
    from PIL import Image, ImageDraw, ImageOps

    sheets = []
    columns, rows = 5, 2
    tile_width, tile_height, label_height = 230, 374, 26
    for offset in range(0, len(frames), columns * rows):
        page = frames[offset : offset + columns * rows]
        canvas = Image.new("RGB", (columns * tile_width, rows * (tile_height + label_height)), "#16181b")
        draw = ImageDraw.Draw(canvas)
        for index, item in enumerate(page):
            x, y = index % columns * tile_width, index // columns * (tile_height + label_height)
            with Image.open(root / item["path"]) as frame:
                tile = ImageOps.contain(frame.convert("RGB"), (tile_width - 6, tile_height))
                canvas.paste(tile, (x + (tile_width - tile.width) // 2, y + label_height))
            draw.text((x + 7, y + 5), f'{item["elapsed_seconds"]:.3f}s  frame {item["index"]}', fill="white")
        sheet = output / f"contact_{len(sheets) + 1:02d}.jpg"
        canvas.save(sheet, quality=92)
        sheets.append(relative(sheet, root))
    return sheets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--scene-threshold", type=float, default=0.30)
    parser.add_argument("--max-frames", type=int, default=120)
    parser.add_argument("--dense", type=parse_window, action="append", default=[])
    parser.add_argument("--dense-interval", type=float, default=0.25)
    parser.add_argument("--sheets", action="store_true")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[4]
    video, output = args.video.resolve(), args.output_dir.resolve()
    for path in (video, output):
        if not path.is_relative_to(root):
            parser.error("place inputs and outputs inside the project")
    if not video.is_file():
        parser.error(f"video not found: {video}")
    if not (math.isfinite(args.interval) and math.isfinite(args.dense_interval)
            and min(args.interval, args.dense_interval) > 0
            and 2 <= args.max_frames <= 300 and 0 <= args.scene_threshold <= 1):
        parser.error("invalid sampling options")
    probe, ffmpeg = shutil.which("ffprobe"), shutil.which("ffmpeg")
    if not probe or not ffmpeg:
        parser.error("ffprobe and ffmpeg must be available on PATH")

    flags = [ffmpeg, "-hide_banner", "-nostdin", "-xerror", "-err_detect", "explode"]
    metadata = json.loads(run([probe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)]).stdout)
    streams = metadata.get("streams", [])
    primary_video = next((item for item in streams if item.get("codec_type") == "video"), None)
    if primary_video is None or primary_video.get("disposition", {}).get("attached_pic"):
        parser.error("the first video stream must contain the reference clip")
    audio = [item for item in streams if item.get("codec_type") == "audio"]
    timed = json.loads(run([
        probe, "-v", "error", "-select_streams", "v:0", "-show_frames",
        "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", str(video),
    ]).stdout)["frames"]
    timestamps = [float(item["best_effort_timestamp_time"]) for item in timed]
    if not timestamps or timestamps != sorted(timestamps):
        raise RuntimeError("missing or unordered video frame timestamps")
    source_start = timestamps[0]
    elapsed = [timestamp - source_start for timestamp in timestamps]
    if any(end > elapsed[-1] + 0.001 for _, end in args.dense):
        parser.error(f"dense window exceeds final video frame at {elapsed[-1]:.3f}s")
    digest = sha256_file(video)

    output.mkdir(parents=True, exist_ok=False)
    result = run([
        *flags, "-loglevel", "error", "-progress", "pipe:1", "-i", str(video),
        "-map", "0:v:0", "-map", "0:a?", "-f", "null", "-",
    ])
    counts = re.findall(r"(?m)^frame=(\d+)$", result.stdout)
    if result.stderr.strip() or "progress=end" not in result.stdout or not counts or int(counts[-1]) != len(timestamps):
        raise RuntimeError("full decode did not match the decoded frame inventory")
    scenes = run([
        *flags, "-copyts", "-i", str(video), "-map", "0:v:0",
        "-vf", f"select=gt(scene\\,{args.scene_threshold}),showinfo",
        "-an", "-f", "null", "-",
    ])
    cuts = sorted({round(float(match.group(1)) - source_start, 6)
                   for match in PTS_RE.finditer(scenes.stderr)})
    last = elapsed[-1]
    regular = [min(i * args.interval, last) for i in range(min(math.ceil(last / args.interval), args.max_frames) + 1)]
    if last / args.interval > args.max_frames:
        # Keep regular samples distributed across the whole clip before adding scene candidates.
        regular = [last * i / (args.max_frames - 1) for i in range(args.max_frames)]
    dense_targets = []
    for start, end in args.dense:
        span = (end - start) / args.dense_interval
        if span >= args.max_frames:
            parser.error("dense window exceeds frame budget")
        dense_targets.extend(min(start + i * args.dense_interval, end) for i in range(math.ceil(span) + 1))

    def nearest(second):
        after = min(bisect_left(elapsed, second), len(elapsed) - 1)
        before = max(after - 1, 0)
        return before if abs(elapsed[before] - second) < abs(elapsed[after] - second) else after

    dense_indices = {nearest(t) for t in dense_targets}
    base_indices = {nearest(t) for t in bounded_timestamps([0.0, last, *regular, *cuts], last + 0.001, args.max_frames)}
    selected = sorted({0, len(timestamps) - 1} | base_indices | dense_indices)
    if len(selected) > args.max_frames:
        parser.error("selected frames exceed budget; increase --max-frames or sample less densely")

    frame_dir = output / "frames"
    frame_dir.mkdir()
    selector = "+".join(f"eq(n\\,{index})" for index in selected)
    run([
        *flags, "-loglevel", "error", "-i", str(video), "-map", "0:v:0",
        "-vf", f"select={selector}", "-an", "-fps_mode", "passthrough",
        "-c:v", "mjpeg", "-q:v", "2", str(frame_dir / "frame_%04d.jpg"),
    ])
    extracted = sorted(frame_dir.glob("frame_*.jpg"))
    if len(extracted) != len(selected) or any(not file.stat().st_size for file in extracted):
        raise RuntimeError("extracted frame count or byte size mismatch")
    frames = []
    for index, file in zip(selected, extracted, strict=True):
        stamp = round(elapsed[index], 6)
        target = frame_dir / f"frame_{index:06d}_{stamp:010.6f}s.jpg"
        frames.append((file, target, index, stamp))
    # Rename only after all sequential names are inventoried.
    records = []
    for file, target, index, stamp in frames:
        file.rename(target)
        records.append({
            "index": index, "timestamp": timestamps[index], "elapsed_seconds": stamp,
            "path": relative(target, root), "sha256": sha256_file(target),
        })

    sheets = write_review_sheets(records, output, root) if args.sheets else []
    if sha256_file(video) != digest:
        raise RuntimeError("source bytes changed during validation")
    manifest = {
        "manifest_version": "commerce-v001",
        "source": {
            "path": relative(video, root), "bytes": video.stat().st_size, "sha256": digest,
            "duration_seconds": float(primary_video.get("duration") or metadata["format"]["duration"]),
            "fps": parse_rate(primary_video.get("avg_frame_rate")),
            "width": primary_video["width"], "height": primary_video["height"],
            "video_codec": primary_video["codec_name"], "has_audio": bool(audio),
            "audio_codecs": [item["codec_name"] for item in audio],
        },
        "streams": streams,
        "container_duration_seconds": float(metadata["format"]["duration"]),
        "full_decode": {"status": "passed", "video_frames": len(timestamps), "audio_streams": len(audio)},
        "sampling": {"interval_seconds": args.interval, "scene_threshold": args.scene_threshold,
                     "scene_candidates_seconds": cuts, "dense_windows_seconds": args.dense,
                     "dense_interval_seconds": args.dense_interval},
        "frames": records,
        "contact_sheets": sheets,
        "visual_review": "recorded separately after viewing",
    }
    path = output / "video_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{path} | decoded {len(timestamps)} frames | extracted {len(records)}")


if __name__ == "__main__":
    main()
