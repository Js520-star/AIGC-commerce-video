import argparse
import json
import subprocess
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image, ImageDraw


WIDTH, HEIGHT = 1080, 1922
WAIST_Y, WAIST_BOTTOM = 980, 1150
COLORS = ["dark", "pink", "green", "yellow", "light"]
CHECK_FRAMES = [0, 15, 30, 45, 60, 75, 91]
FF_OPTS = ["-hide_banner", "-loglevel", "error", "-xerror"]


def outline(values):
    lt_x, lt_y, rt_x, rt_y, lo_x, lo_y, la_x, la_y, bc_x, bc_y, ra_x, ra_y, ro_x, ro_y = values
    lt, rt = np.array([lt_x, lt_y]), np.array([rt_x, rt_y])
    lo, la = np.array([lo_x, lo_y]), np.array([la_x, la_y])
    ro, ra = np.array([ro_x, ro_y]), np.array([ra_x, ra_y])
    bc = np.array([bc_x, bc_y])
    mid = (lt + rt) / 2 + [0, 7]
    cl = bc + [-8, -4]
    cr = bc + [8, -5]
    return np.stack([
        lt, (lt + mid) / 2 + [0, 1.4], mid, (mid + rt) / 2 + [0, 1.4], rt,
        (rt + ro) / 2 + [3, 0], ro, ra, (ra + cr) / 2 + [-2, 3],
        cr, bc, cl, (cl + la) / 2 + [1, 4], la, lo,
        (lo + lt) / 2 + [-3, 0],
        mid * .68 + bc * .32, mid * .32 + bc * .68,
    ]).astype(np.float32)


def bilinear_vectors(field, pts):
    sampled = cv.remap(field, pts[..., 0].reshape(1, -1), pts[..., 1].reshape(1, -1),
                       cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
    return sampled.reshape(pts.shape)


def track(frames, keyframes):
    gray = [cv.cvtColor(im, cv.COLOR_RGB2GRAY) for im in frames]
    flow = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_FAST)
    flow.setVariationalRefinementIterations(3)
    fields = [(flow.calc(a, b, None), flow.calc(b, a, None)) for a, b in zip(gray, gray[1:])]
    anchors = {int(n): np.stack([outline(p) for p in row]) for n, row in keyframes.items()}
    result = [None] * len(frames)
    for a, b in zip(sorted(anchors), sorted(anchors)[1:]):
        fw, bw = {a: anchors[a]}, {b: anchors[b]}
        for n in range(a, b):
            fw[n+1] = fw[n] + bilinear_vectors(fields[n][0], fw[n])
        for n in range(b, a, -1):
            bw[n-1] = bw[n] + bilinear_vectors(fields[n-1][1], bw[n])
        for n in range(a, b+1):
            weight = (n-a)/(b-a)
            result[n] = ((1-weight)*fw[n]+weight*bw[n]).astype(np.float32)
    return result


def tps_map(control, values, grid):
    delta = control[:, None] - control[None, :]
    r2 = np.sum(delta * delta, axis=-1)
    kernel = r2 * np.log(r2 + 1e-12)
    p = np.column_stack([np.ones(len(control)), control])
    model = np.block([[kernel + np.eye(len(control)) * .001, p], [p.T, np.zeros((3, 3))]])
    coef = np.linalg.solve(model, np.vstack([values, np.zeros((3, 2))]))
    flat = grid.reshape(-1, 2)
    distances = np.sum((flat[:, None, :] - control[None, :, :])**2, axis=-1)
    interpolated = (distances * np.log(distances+1e-12)) @ coef[:-3] + np.column_stack(
        [np.ones(len(flat)), flat]) @ coef[-3:]
    return interpolated.reshape(grid.shape).astype(np.float32)


def source_texture(path):
    img = np.asarray(Image.open(path).convert("RGB").resize((240, 240), Image.Resampling.LANCZOS))
    controls = np.array([
        [33, 36], [76, 39], [120, 42], [169, 40], [205, 36],
        [213, 92], [225, 141], [190, 112], [169, 164], [153, 216],
        [120, 218], [87, 216], [72, 164], [50, 112], [15, 141],
        [25, 91], [120, 83], [120, 157],
    ], dtype=np.float32)
    # A narrow fringe can be mapped outside the photographed front.
    # Use only texture from this same garment there.
    uv_mask = np.zeros(img.shape[:2], np.uint8)
    cv.fillPoly(uv_mask, [np.rint(controls[:16]).astype(np.int32)], 255)
    invalid = cv.dilate(uv_mask, np.ones((17, 17), np.uint8))
    usable = (invalid > 0) & (uv_mask == 0)
    safe = cv.inpaint(img, usable.astype(np.uint8) * 255, 4, cv.INPAINT_TELEA)
    return safe, controls


def soft_mask(rgb, coords, body_number):
    poly = np.zeros(rgb.shape[:2], np.uint8)
    cv.fillPoly(poly, [np.rint(coords[:16]).astype(np.int32)], 255)
    eroded = cv.erode(poly, np.ones((9, 9), np.uint8))
    expanded = cv.dilate(poly, np.ones((9, 9), np.uint8))
    seed = np.full(poly.shape, cv.GC_BGD, np.uint8)
    seed[expanded > 0] = cv.GC_PR_BGD
    seed[poly > 0] = cv.GC_PR_FGD
    seed[eroded > 0] = cv.GC_FGD
    if np.any(seed == cv.GC_FGD) and np.any(seed == cv.GC_BGD):
        try:
            cv.grabCut(rgb, seed, None, np.zeros((1, 65)), np.zeros((1, 65)), 1, cv.GC_INIT_WITH_MASK)
            fitted = np.isin(seed, [cv.GC_FGD, cv.GC_PR_FGD]).astype(np.uint8) * 255
        except cv.error:
            fitted = poly
    else:
        fitted = poly
    # Prevent red gloves and dark sleeves crossing the product from being covered.
    if body_number in (0, 3, 4):
        hsv = cv.cvtColor(rgb, cv.COLOR_RGB2HSV)
        edge_band = (expanded > 0) & (eroded == 0)
        red = ((hsv[:, :, 0] < 12) | (hsv[:, :, 0] > 159)) & (hsv[:, :, 1] > 150) & (hsv[:, :, 2] < 218)
        if body_number == 0:
            dark_sleeve = ((hsv[:, :, 0] < 26) & (hsv[:, :, 1] > 108) & (hsv[:, :, 2] < 147))
            fitted[edge_band & dark_sleeve] = 0
        else:
            fitted[edge_band & red] = 0
    fitted = cv.morphologyEx(fitted, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    return cv.GaussianBlur(fitted.astype(np.float32) / 255, (7, 7), 1.15)


def replace_region(roi, pts, textures):
    output = roi.copy()
    edited = np.zeros(roi.shape[:2], bool)
    for i, (coords, (texture, uv)) in enumerate(zip(pts, textures)):
        x_min, y_min = np.maximum(np.floor(coords.min(axis=0)).astype(int) - 10, [0, 0])
        x_max, y_max = np.minimum(np.ceil(coords.max(axis=0)).astype(int) + 11, [roi.shape[1], roi.shape[0]])
        starting = roi[y_min:y_max, x_min:x_max]
        coords = coords - np.array([x_min, y_min], np.float32)
        span = np.array([x_max-x_min, y_max-y_min], np.float32)
        yy, xx = np.mgrid[:starting.shape[0], :starting.shape[1]]
        world = np.stack([xx, yy], axis=-1).astype(np.float32) / span
        mapping = tps_map(coords / span, uv, world)
        mapping[:, :, 0] = np.clip(mapping[:, :, 0], 13, 227)
        mapping[:, :, 1] = np.clip(mapping[:, :, 1], 34, 216)
        fabric = cv.remap(texture, mapping[:, :, 0], mapping[:, :, 1], cv.INTER_LINEAR,
                          borderMode=cv.BORDER_REPLICATE).astype(np.float32)
        alpha = soft_mask(starting, coords, i)
        in_cloth = alpha > .93
        luminance = cv.cvtColor(starting, cv.COLOR_RGB2GRAY).astype(np.float32)
        if np.any(in_cloth):
            # Recover smooth lighting changes without carrying the old logo's sharp strokes.
            low, mid, high = np.percentile(luminance[in_cloth], [19, 43, 72])
            tone = np.clip(luminance, low, high)
            tone = cv.medianBlur(tone.astype(np.uint8), 9).astype(np.float32)
            tone = cv.GaussianBlur(tone, (0, 0), 9)
            strength = .53 if i == 0 else .62
            fabric += (np.clip(tone-mid, -21, 21) * strength + (6 if i<2 else -1))[..., None]
        fabric = cv.GaussianBlur(fabric, (3, 3), .61)
        local = np.rint(np.clip(fabric, 0, 255) * alpha[..., None] +
                        starting * (1-alpha[..., None])).clip(0,255).astype(np.uint8)
        output[y_min:y_max, x_min:x_max] = local
        edited[y_min:y_max, x_min:x_max] |= alpha > 0.002
    return output, edited


def preview(frames, tracker, textures, destination):
    panel = Image.new("RGB", (WIDTH, len(CHECK_FRAMES) * 191), "#161517")
    labels = ImageDraw.Draw(panel)
    for row, n in enumerate(CHECK_FRAMES):
        rendered, _ = replace_region(frames[n], tracker[n], textures)
        panel.paste(Image.fromarray(rendered), (0, row * 191))
        labels.text((5, row*191+172), str(n), fill="white")
    panel.save(destination, quality=95)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("ffmpeg")
    parser.add_argument("source", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--output", type=Path)
    cfg=parser.parse_args()
    cv.setNumThreads(3)
    anchors=json.loads((cfg.folder/"局部跟踪坐标_v001.json").read_text(encoding="utf-8"))
    src=subprocess.check_output([cfg.ffmpeg, *FF_OPTS, "-i", str(cfg.source), "-an",
        "-vf", f"crop={WIDTH}:{WAIST_BOTTOM-WAIST_Y}:0:{WAIST_Y}", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
    frames=np.frombuffer(src,np.uint8).reshape(-1,WAIST_BOTTOM-WAIST_Y,WIDTH,3)
    if len(frames)!=92:
        raise ValueError("Expected 92 complete source frames")
    tracks=track(frames,anchors)
    materials=[source_texture(cfg.folder/(color+".jpg")) for color in COLORS]
    if cfg.preview:
        preview(frames,tracks,materials,cfg.folder/"局部换款全程预览_v001.jpg")
        return
    if cfg.output is None or cfg.output.exists():
        raise ValueError("A new output path is required")
    render(cfg, tracks, materials)


def render(cfg, tracks, materials):
    pic=cfg.output.with_suffix(".picture.writing.mp4")
    tmp=cfg.output.with_suffix(".writing.mp4")
    frame_size=WIDTH*HEIGHT*3
    changes=[]
    with subprocess.Popen([cfg.ffmpeg,*FF_OPTS,"-i",str(cfg.source),"-an","-pix_fmt","rgb24","-f",
                           "rawvideo","pipe:1"],stdout=subprocess.PIPE) as decoder, \
         subprocess.Popen([cfg.ffmpeg,*FF_OPTS,"-n","-f","rawvideo","-pixel_format","rgb24",
                           "-video_size",f"{WIDTH}x{HEIGHT}","-framerate","30","-i","pipe:0","-an",
                           "-c:v","h264_mf","-b:v","13500k","-pix_fmt","yuv420p","-movflags",
                           "+faststart",str(pic)],stdin=subprocess.PIPE) as encoder:
        for n, pts in enumerate(tracks):
            sample=decoder.stdout.read(frame_size)
            if len(sample)!=frame_size:
                raise RuntimeError("Incomplete video decode")
            frame=np.frombuffer(sample,np.uint8).reshape(HEIGHT,WIDTH,3).copy()
            roi=frame[WAIST_Y:WAIST_BOTTOM]
            rendered,region=replace_region(roi,pts,materials)
            difference=np.any(roi != rendered, axis=2)
            if np.any(difference & ~region):
                # Values below alpha 0.002 still round to the same color for these inputs.
                raise RuntimeError("Unexpected change outside replacement masks")
            changes.append(int(np.count_nonzero(difference)))
            roi[:]=rendered
            encoder.stdin.write(frame.tobytes())
        if decoder.stdout.read(1) or decoder.wait()!=0:
            raise RuntimeError("Wrong decode end")
        encoder.stdin.close()
        if encoder.wait()!=0:
            raise RuntimeError("Video encoding failed")
    subprocess.run([cfg.ffmpeg,*FF_OPTS,"-n","-i",str(pic),"-i",str(cfg.source),"-map","0:v:0",
                    "-map","1:a:0","-c","copy","-movflags","+faststart",str(tmp)],check=True)
    tmp.rename(cfg.output)
    pic.unlink()
    print(json.dumps({"frames": len(changes), "changedPixelsMin": min(changes), "changedPixelsMax": max(changes)}))


if __name__ == "__main__":
    main()
