import argparse
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw


WIDTH, HEIGHT = 1080, 1920
X0, Y0, SIDE = 170, 50, 660
ANCHOR = 38
FF = ["-hide_banner", "-loglevel", "error", "-xerror"]
FACE_OUTLINE = [
    (392, 180), (421, 186), (452, 220), (471, 270), (482, 326),
    (490, 381), (490, 433), (480, 478), (461, 526), (435, 552),
    (405, 567), (365, 570), (322, 562), (279, 549), (242, 528),
    (218, 502), (205, 471), (207, 432), (222, 394), (244, 354),
    (270, 330), (307, 306), (341, 267), (367, 229),
]


def smooth_range(x, a, b):
    q = np.clip((x - a) / (b - a), 0, 1)
    return q * q * (3 - 2 * q)


def read_crops(ffmpeg, source):
    video = subprocess.check_output([ffmpeg, *FF, "-i", str(source), "-an", "-vf",
        f"crop={SIDE}:{SIDE}:{X0}:{Y0}", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
    crops = np.frombuffer(video, np.uint8).reshape(-1, SIDE, SIDE, 3)
    if len(crops) != 90:
        raise ValueError("Unexpected frame count")
    return crops


def mapping(crops):
    yy, xx = np.mgrid[:SIDE, :SIDE].astype(np.float32)
    grid = np.stack((xx, yy), axis=-1)
    gray = [cv2.cvtColor(im, cv2.COLOR_RGB2GRAY) for im in crops]
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow.setVariationalRefinementIterations(4)
    raw_maps = [
        np.zeros_like(grid) if i == ANCHOR else flow.calc(im, gray[ANCHOR], None)
        for i, im in enumerate(gray)
    ]
    maps = []
    for i, center in enumerate(raw_maps):
        estimate = .78 * center + .11 * raw_maps[max(i - 1, 0)] + .11 * raw_maps[min(i + 1, len(raw_maps)-1)]
        maps.append(grid + estimate)
    return maps


def remap(image, grid):
    return cv2.remap(image, grid[..., 0], grid[..., 1], cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE)


def build_layers(synthetic):
    photo = np.ascontiguousarray(Image.open(synthetic).convert("RGB").resize((SIDE, SIDE), Image.Resampling.LANCZOS))
    mask = np.zeros((SIDE, SIDE), np.uint8)
    cv2.fillPoly(mask, [np.array(FACE_OUTLINE, np.int32)], 255)
    inner = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    feather = smooth_range(inner, 0, 20)
    yy, xx = np.mgrid[:SIDE, :SIDE].astype(np.float32)
    opening = np.exp(-2.3 * (((xx-396)/61)**2 + ((yy-473)/31)**2)).astype(np.float32)
    eyes = np.maximum(
        np.exp(-2.8 * (((xx-341)/44)**2 + ((yy-349)/16)**2)),
        np.exp(-2.8 * (((xx-445)/35)**2 + ((yy-353)/15)**2)),
    ).astype(np.float32)
    return photo, feather, opening, eyes


def blend(crop, anchor, grid, layers, index):
    face, feather, opening, eyes = layers
    alpha = remap(feather, grid)
    candidate = remap(face, grid).astype(np.float32)
    guide = remap(anchor, grid)
    current = crop.astype(np.float32)
    ref_mouth = remap(opening, grid)
    ref_eyes = remap(eyes, grid)
    # Add the changing part of the mouth and eyes from the source, keeping the new facial appearance.
    source_luma = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
    key_luma = cv2.cvtColor(guide, cv2.COLOR_RGB2GRAY).astype(np.float32)
    change = source_luma - key_luma
    expression = ref_eyes * .20 * np.clip(change, -33, 31)
    candidate += expression[..., None]
    # Keep authentic mouth movement during the short opening in the original take.
    open_strength = smooth_range(index, 13, 21) * (1 - smooth_range(index, 35, 43))
    mouth_mix = smooth_range(ref_mouth, .14, .51) * open_strength
    candidate = candidate * (1 - mouth_mix[..., None]) + current * mouth_mix[..., None]
    fit_area = (alpha > .96) & (ref_mouth < .08) & (ref_eyes < .08)
    tone_shift = np.median(current[fit_area] - guide[fit_area], axis=0) if np.any(fit_area) else np.zeros(3)
    candidate += np.clip(tone_shift, -9, 9)[None, None, :] * .55
    merged = np.rint(np.clip(candidate, 0, 255) * alpha[..., None] +
                     current * (1-alpha[..., None])).clip(0, 255).astype(np.uint8)
    return merged, np.any(crop != merged, axis=-1)


def patch_yuv(planar, replacement, changes):
    pixels = WIDTH * HEIGHT
    yplane = planar[:pixels].reshape(HEIGHT, WIDTH)[Y0:Y0+SIDE, X0:X0+SIDE]
    uplane = planar[pixels:pixels+pixels//4].reshape(HEIGHT//2, WIDTH//2)[Y0//2:(Y0+SIDE)//2, X0//2:(X0+SIDE)//2]
    vplane = planar[pixels+pixels//4:].reshape(HEIGHT//2, WIDTH//2)[Y0//2:(Y0+SIDE)//2, X0//2:(X0+SIDE)//2]
    r, g, b = replacement.astype(np.float32).transpose(2, 0, 1)
    y = .2126 * r + .7152 * g + .0722 * b
    yplane[changes] = np.rint(16 + y[changes] * 219/255).clip(16,235).astype(np.uint8)
    cb = 128 + (b-y) * (224/(255*1.8556))
    cr = 128 + (r-y) * (224/(255*1.5748))
    spatial = changes.reshape(SIDE//2, 2, SIDE//2, 2)
    counts = spatial.sum(axis=(1, 3))
    used = counts > 0
    for plane, chroma in ((uplane, cb), (vplane, cr)):
        totals = (chroma.reshape(SIDE//2, 2, SIDE//2, 2) * spatial).sum(axis=(1, 3))
        plane[used] = np.rint((totals[used]+plane[used]*(4-counts[used]))/4).clip(16,240)


def write_video(ffmpeg, source, destination, crops, maps, layers):
    frame_len = WIDTH * HEIGHT * 3 // 2
    picture = destination.with_suffix(".picture.writing.mp4")
    mux = destination.with_suffix(".writing.mp4")
    counts = []
    decoder = [ffmpeg, *FF, "-i", str(source), "-map", "0:v:0", "-an", "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"]
    encoder = [ffmpeg, *FF, "-n", "-f", "rawvideo", "-pixel_format", "yuv420p", "-video_size",
        f"{WIDTH}x{HEIGHT}", "-framerate", "30", "-i", "pipe:0", "-an", "-c:v", "h264_mf", "-b:v", "16000k",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-color_range", "tv", "-movflags", "+faststart", str(picture)]
    with subprocess.Popen(decoder, stdout=subprocess.PIPE) as dec, subprocess.Popen(encoder, stdin=subprocess.PIPE) as enc:
        for index, (crop, grid) in enumerate(zip(crops, maps)):
            raw = dec.stdout.read(frame_len)
            if len(raw) != frame_len:
                raise IOError(f"Incomplete input at frame {index}")
            frame = np.frombuffer(raw, dtype=np.uint8).copy()
            patch, changed = blend(crop, crops[ANCHOR], grid, layers, index)
            counts.append(int(np.count_nonzero(changed)))
            patch_yuv(frame, patch, changed)
            enc.stdin.write(frame.tobytes())
        if dec.stdout.read(1) or dec.wait() != 0:
            raise IOError("Unexpected video decode end")
        enc.stdin.close()
        if enc.wait() != 0:
            raise IOError("Video encode failed")
    subprocess.run([ffmpeg, *FF, "-n", "-i", str(picture), "-i", str(source), "-map", "0:v:0",
                    "-map", "1:a:0", "-c", "copy", "-movflags", "+faststart", str(mux)], check=True)
    mux.rename(destination)
    picture.unlink()
    return {"frames":len(counts), "pixelsChangedBeforeEncodingMin":min(counts), "pixelsChangedBeforeEncodingMax":max(counts)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ffmpeg")
    parser.add_argument("src", type=Path)
    parser.add_argument("face", type=Path)
    parser.add_argument("preview", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cv2.setNumThreads(4)
    crops = read_crops(args.ffmpeg, args.src)
    maps = mapping(crops)
    layers = build_layers(args.face)
    times = [0, 11, 23, 34, 38, 46, 57, 68, 80, 89]
    panel = Image.new("RGB", (1250, 628), "#242424")
    draw = ImageDraw.Draw(panel)
    for i, n in enumerate(times):
        merged, _ = blend(crops[n], crops[ANCHOR], maps[n], layers, n)
        thumb = Image.fromarray(merged).crop((110,95,590,650)).resize((250,289))
        x, y = i%5*250, i//5*314
        panel.paste(thumb, (x,y))
        draw.text((x+7,y+291), f"frame {n}  {n/30:.2f}s", fill="white")
    panel.save(args.preview, quality=94)
    if args.output is not None:
        if args.output.exists():
            raise FileExistsError(args.output)
        print(json.dumps(write_video(args.ffmpeg, args.src,args.output,crops,maps,layers)))


if __name__ == "__main__":
    main()
