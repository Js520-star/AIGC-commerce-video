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


def signed_edge(poly):
    inside = cv.distanceTransform(poly, cv.DIST_L2, 3)
    outside = cv.distanceTransform(255-poly, cv.DIST_L2, 3)
    return inside-outside


def softstep(a, b, v):
    x = np.clip((v-a)/(b-a), 0, 1)
    return x*x*(3-2*x)


def replace_region(roi, pts, textures):
    output = roi.copy()
    region = np.zeros(roi.shape[:2], bool)
    for i,(coords,(texture,uv)) in enumerate(zip(pts,textures)):
        x0,y0 = np.maximum(np.floor(coords.min(axis=0)).astype(int)-12,[0,0])
        x1,y1 = np.minimum(np.ceil(coords.max(axis=0)).astype(int)+13,[roi.shape[1],roi.shape[0]])
        original = roi[y0:y1,x0:x1]
        coords = coords-np.array([x0,y0], np.float32)
        span = np.array([x1-x0,y1-y0],np.float32)
        yy,xx = np.mgrid[:original.shape[0],:original.shape[1]]
        grid = np.stack([xx,yy],axis=-1).astype(np.float32)/span
        mapping = tps_map(coords/span,uv,grid)
        u,v = mapping[...,0],mapping[...,1]
        sample = cv.remap(texture,np.clip(u,13,227),np.clip(v,34,216),cv.INTER_LINEAR,
                          borderMode=cv.BORDER_REPLICATE).astype(np.float32)
        poly = np.zeros(original.shape[:2],np.uint8)
        cv.fillPoly(poly,[np.rint(coords[:16]).astype(np.int32)],255)
        edge = signed_edge(poly)
        neutral = (edge>=9)&(v>119)&(v<204)&(u>66)&(u<175)
        ref = original[neutral]
        if len(ref)<30:
            ref = original[(edge>7)&(v>105)]
        if len(ref)==0:
            continue
        base = np.median(ref,axis=0).astype(np.float32)
        reference_color = np.median(texture[161:198,96:144].reshape(-1,3),axis=0)
        fabric = base + .83*(sample-reference_color)
        luminance = cv.cvtColor(original,cv.COLOR_RGB2GRAY).astype(np.float32)
        base_light = float(base@np.array([.299,.587,.114]))
        recovered = cv.GaussianBlur(np.clip(luminance,base_light-19,base_light+17),(0,0),9)
        strength = np.where((edge>7)&(v>111),.37,.21)
        fabric += np.clip(recovered-base_light,-13,13)[...,None]*strength[...,None]
        fabric = cv.GaussianBlur(fabric.astype(np.float32),(3,3),.72)
        alpha = softstep(-.6,7.2,edge)
        logo = (u>20)&(u<225)&(v>35)&(v<93)&(edge>-4)
        close = np.abs(original.astype(np.float32)-base).mean(axis=2)<[47,37,36,31,37][i]
        alpha = np.maximum(alpha,softstep(-4.2,2.3,edge)*logo*close)
        hsv = cv.cvtColor(original,cv.COLOR_RGB2HSV)
        # Additional opaque coverage only for pale printed strokes on the old front waistband.
        # Skin at the waistband edge is warmer than either dark or light gray cotton.
        if i in (0,4):
            src = original.astype(np.float32)
            warm = src[...,0]-src[...,2]
            likelihood = (warm < (base[0]-base[2]+20)) & (hsv[...,1]<103)
            spot = (u>4)&(u<238)&(v>28)&(v<109)&(edge>-7)&likelihood
            light_print = luminance > base_light + (12 if i==0 else 7)
            reinforced = softstep(-7,0.0,edge) * spot * light_print
            reinforced = cv.GaussianBlur(reinforced.astype(np.float32),(3,3),.62)
            alpha = np.maximum(alpha,reinforced)
        if i in (3,4):
            red = ((hsv[...,0]<12)|(hsv[...,0]>160))&(hsv[...,1]>145)&(hsv[...,2]<240)
            alpha[red]=0
        if i==0:
            sleeve = (hsv[...,0]<26)&(hsv[...,1]>103)&(hsv[...,2]<158)&(edge<7)
            alpha[sleeve]=0
        alpha = cv.GaussianBlur(alpha.astype(np.float32),(3,3),.52)
        merged = np.rint(np.clip(fabric,0,255)*alpha[...,None]+original*(1-alpha[...,None])).clip(0,255).astype(np.uint8)
        output[y0:y1,x0:x1]=merged
        region[y0:y1,x0:x1] |= alpha>0
    return output,region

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
    anchors=json.loads((cfg.folder/"局部跟踪坐标_v002.json").read_text(encoding="utf-8"))
    src=subprocess.check_output([cfg.ffmpeg, *FF_OPTS, "-i", str(cfg.source), "-an",
        "-vf", f"crop={WIDTH}:{WAIST_BOTTOM-WAIST_Y}:0:{WAIST_Y}", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
    frames=np.frombuffer(src,np.uint8).reshape(-1,WAIST_BOTTOM-WAIST_Y,WIDTH,3)
    if len(frames)!=92:
        raise ValueError("Expected 92 complete source frames")
    tracks=track(frames,anchors)
    materials=[source_texture(cfg.folder/(color+".jpg")) for color in COLORS]
    if cfg.preview:
        preview(frames,tracks,materials,cfg.folder/"局部换款全程预览_v003.jpg")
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
