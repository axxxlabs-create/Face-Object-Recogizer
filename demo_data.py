"""Generated, non-person examples for testing the Training Center workflow only."""
import io
import numpy as np
from PIL import Image, ImageDraw

DEMO_NAME='Demo: colored shapes (synthetic)'
DEMO_RIGHTS='Locally generated synthetic shapes; no downloaded or personal images. Workflow demonstration only; not real-world training evidence.'
DEMO_LABELS=('red circle','blue square')

def samples():
    for cls,lab in enumerate(DEMO_LABELS):
        for i,split in enumerate(['train']*6+['val']*2+['test']*2):
            rng=np.random.default_rng(191000+cls*100+i)
            # Vary layout and backgrounds to avoid reusing copies between splits.
            bg=rng.integers(20,90,(8,8,3),dtype=np.uint8)
            im=Image.fromarray(bg).resize((128,128),Image.Resampling.NEAREST)
            x,y=map(int,rng.integers(12,34,2)); s=int(rng.integers(60,84))
            draw=ImageDraw.Draw(im); color=(int(rng.integers(210,255)),35,45) if cls==0 else (35,65,int(rng.integers(210,255)))
            (draw.ellipse if cls==0 else draw.rectangle)((x,y,x+s,y+s),fill=color)
            b=io.BytesIO();im.save(b,'PNG');yield lab,split,b.getvalue()
