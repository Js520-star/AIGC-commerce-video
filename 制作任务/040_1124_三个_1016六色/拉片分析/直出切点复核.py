import cv2
import numpy as np
from PIL import Image, ImageDraw
from pathlib import Path
import sys

clip=Path(sys.argv[1])
dest=Path(sys.argv[2])
take=[int(v) for v in sys.argv[3].split(",")]
c=cv2.VideoCapture(str(clip))
frames=[]
while True:
    ok,f=c.read()
    if not ok:break
    frames.append(f)
u=[]
for f in frames:
    # All clips put the product around the image midpoint. Use a narrow ROI and print only large changes.
    h,w=f.shape[:2]
    roi=f[int(h*.494):int(h*.546),int(w*.45):int(w*.56)]
    u.append(np.median(cv2.cvtColor(roi,cv2.COLOR_BGR2LAB),axis=(0,1)))
for j in range(1,len(u)):
    a,b=np.asarray(u[j-1]),np.asarray(u[j])
    if np.linalg.norm(a-b)>=9:
        print(j,round(j/30,3),a.round().astype(int).tolist(),b.round().astype(int).tolist())
for start in range(0,len(take),15):
    group=take[start:start+15]
    sheet=Image.new("RGB",(1100,(255+20)*((len(group)+6)//7)),"#1a1a1a")
    g=ImageDraw.Draw(sheet)
    for i,j in enumerate(group):
        image=Image.fromarray(cv2.cvtColor(frames[j],cv2.COLOR_BGR2RGB)).resize((143,254))
        x=(i%7)*156;y=(i//7)*275
        sheet.paste(image,(x,y+17))
        g.text((x+3,y+1),str(j),fill="white")
    sheet.save(dest/("frame_check_"+str(start//15+1)+".jpg"),quality=94)
