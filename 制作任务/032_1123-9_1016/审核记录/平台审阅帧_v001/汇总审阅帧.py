from PIL import Image, ImageOps, ImageDraw
from pathlib import Path
import sys

base = Path(sys.argv[1])
items = sorted(base.glob("sample_*.jpg"))
if len(items) != 24:
    raise RuntimeError(f"expected 24 two-per-second samples, got {len(items)}")
for start in range(0, len(items), 12):
    sheet = Image.new("RGB", (1332, 820), "#202124")
    pen = ImageDraw.Draw(sheet)
    for i, path in enumerate(items[start:start+12]):
        x, y = (i % 6) * 222, (i // 6) * 410
        video = Image.open(path).convert("RGB")
        sheet.paste(ImageOps.contain(video, (216, 384)), (x, y + 22))
        pen.text((x+4, y+4), f"{(start+i)*0.5:.1f}s", fill="white")
    sheet.save(base / f"review_{start // 12 + 1}.jpg", quality=91)
