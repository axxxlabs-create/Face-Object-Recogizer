"""Optional local COCO object detectors. No uploads or new pip dependencies.
Model formats: OpenCV Zoo NanoDet-m-plus-1.5x_416 and YOLOX-S 2022nov.
See README for upstream references and model licenses.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import urllib.request
import numpy as np

LABELS = tuple('person|bicycle|car|motorcycle|airplane|bus|train|truck|boat|traffic light|fire hydrant|stop sign|parking meter|bench|bird|cat|dog|horse|sheep|cow|elephant|bear|zebra|giraffe|backpack|umbrella|handbag|tie|suitcase|frisbee|skis|snowboard|sports ball|kite|baseball bat|baseball glove|skateboard|surfboard|tennis racket|bottle|wine glass|cup|fork|knife|spoon|bowl|banana|apple|sandwich|orange|broccoli|carrot|hot dog|pizza|donut|cake|chair|couch|potted plant|bed|dining table|toilet|tv|laptop|mouse|remote|keyboard|cell phone|microwave|oven|toaster|sink|refrigerator|book|clock|vase|scissors|teddy bear|hair drier|toothbrush'.split('|'))
ROOT = Path.home()/'.cache/people-organizer/objects'
MODELS = {
    'nanodet': dict(name='NanoDet', filename='object_detection_nanodet_2022nov.onnx', size=3800954, sha='4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186', url='https://huggingface.co/opencv/object_detection_nanodet/resolve/81a2a35b00f92e9bd03f03d9b611076d9aa2f942/object_detection_nanodet_2022nov.onnx'),
    'yolox': dict(name='YOLOX-S', filename='object_detection_yolox_2022nov.onnx', size=35858002, sha='c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063', url='https://huggingface.co/opencv/opencv_zoo/resolve/main/models/object_detection_yolox/object_detection_yolox_2022nov.onnx'),
}

def model_path(key): return ROOT/MODELS[key]['filename']

def verify(path, model):
    if not path.is_file() or path.stat().st_size != model['size']: return False
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()==model['sha']

def install(key):
    m=MODELS[key]; path=model_path(key); path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if verify(path,m): print(f'{m["name"]}: already verified at {path}'); return
    if shutil.disk_usage(path.parent).free < m['size']+16*1024*1024: raise RuntimeError('Not enough free storage for model download')
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.download-'); temp=Path(name)
    try:
        with os.fdopen(fd,'wb') as out, urllib.request.urlopen(m['url'],timeout=45) as response:
            total=0
            while True:
                block=response.read(256*1024)
                if not block: break
                total+=len(block)
                if total>m['size']: raise RuntimeError('Unexpected download size')
                out.write(block)
                print(f'\r{m["name"]}: {total:,}/{m["size"]:,} bytes',end='',flush=True)
            out.flush(); os.fsync(out.fileno())
        print()
        if not verify(temp,m): raise RuntimeError('Model size or SHA-256 mismatch; download rejected')
        os.replace(temp,path); print(f'Verified: {path}')
    finally: temp.unlink(missing_ok=True)

def grid(n):
    x,y=np.meshgrid(np.arange(n),np.arange(n)); return np.column_stack((x.ravel(),y.ravel())).astype(np.float32)

def decode_nano(outputs):
    # Pair classification and distribution regression tensors by spatial size.
    tensors={}
    for out in outputs:
        a=np.asarray(out,dtype=np.float32)
        if a.ndim==3 and a.shape[0]==1: a=a[0]
        if a.ndim!=2 or a.shape[1] not in (80,32): raise ValueError('Unexpected NanoDet output shape')
        tensors[(len(a),a.shape[1])]=a
    boxes=[]; scores=[]
    for stride in (8,16,32,64):
        n=416//stride
        for side in {n,(416+stride-1)//stride}:
            if (side*side,80) not in tensors: continue
            cls=tensors.pop((side*side,80)); reg=tensors.pop((side*side,32))
            centers=grid(side)*stride+(stride-1)/2
            reg=reg.reshape(-1,4,8); exp=np.exp(reg-reg.max(axis=2,keepdims=True))
            dist=(exp@np.arange(8,dtype=np.float32))/exp.sum(axis=2)*stride
            boxes.append(np.column_stack((centers-dist[:,:2],centers+dist[:,2:])))
            scores.append(cls)
    if not boxes or tensors: raise ValueError('Unexpected NanoDet feature levels')
    return np.concatenate(boxes),np.concatenate(scores)

def decode_yolox(outputs):
    a=np.asarray(outputs[0],dtype=np.float32).reshape(-1,85)
    coords=np.concatenate([grid(640//s) for s in (8,16,32)])
    stride=np.concatenate([np.full((640//s)**2,s,dtype=np.float32) for s in (8,16,32)])[:,None]
    if len(a)!=len(coords): raise ValueError('Unexpected YOLOX output shape')
    center=(a[:,:2]+coords)*stride
    half=np.exp(np.clip(a[:,2:4],-20,20))*stride/2
    return np.column_stack((center-half,center+half)),a[:,4:5]*a[:,5:]

class Detector:
    def __init__(self,key):
        import cv2
        self.cv=cv2; self.key=key
        if not verify(model_path(key),MODELS[key]): raise ValueError('Model missing or invalid. Run python object_models.py install '+key)
        self.net=cv2.dnn.readNetFromONNX(str(model_path(key)))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
    def detect(self, image, confidence):
        size=416 if self.key=='nanodet' else 640
        w,h=image.size; ratio=min(size/w,size/h); nw=max(1,int(w*ratio)); nh=max(1,int(h*ratio))
        x=(size-nw)//2 if self.key=='nanodet' else 0; y=(size-nh)//2 if self.key=='nanodet' else 0
        canvas=np.full((size,size,3),0 if self.key=='nanodet' else 114,dtype=np.float32)
        canvas[y:y+nh,x:x+nw]=self.cv.resize(np.asarray(image.convert('RGB')),(nw,nh))
        if self.key=='nanodet': canvas=(canvas-np.array([103.53,116.28,123.675],np.float32))/np.array([57.375,57.12,58.395],np.float32)
        self.net.setInput(canvas.transpose(2,0,1)[None].copy()); outputs=self.net.forward(self.net.getUnconnectedOutLayersNames())
        boxes,scores=(decode_nano if self.key=='nanodet' else decode_yolox)(outputs)
        ids=scores.argmax(axis=1); vals=scores.max(axis=1)
        valid=np.isfinite(boxes).all(axis=1)&np.isfinite(vals)&(vals>=confidence)&(vals<=1)
        boxes=boxes[valid]; ids=ids[valid]; vals=vals[valid]
        if not len(boxes): return []
        boxes[:,[0,2]]=np.clip((boxes[:,[0,2]]-x)/nw,0,1); boxes[:,[1,3]]=np.clip((boxes[:,[1,3]]-y)/nh,0,1)
        boxes[:,2:]-=boxes[:,:2]; valid=(boxes[:,2]>0)&(boxes[:,3]>0)
        boxes,ids,vals=boxes[valid],ids[valid],vals[valid]
        kept=[]
        for cid in np.unique(ids):
            ix=np.where(ids==cid)[0]
            # Pixel-scale coordinates avoid integer rounding in older OpenCV NMS.
            keep=self.cv.dnn.NMSBoxes((boxes[ix]*10000).tolist(),vals[ix].tolist(),confidence,.5)
            kept.extend(ix[np.asarray(keep,dtype=int).reshape(-1)].tolist())
        return [{'label':LABELS[ids[i]],'score':round(float(vals[i]),5),'box':[round(float(v),5) for v in boxes[i]]} for i in sorted(kept,key=lambda i:vals[i],reverse=True)[:100]]

def main():
    p=argparse.ArgumentParser(description='Install or check optional local object weights'); p.add_argument('action',choices=['install','status','check']); p.add_argument('model',nargs='?',choices=list(MODELS)+['all'],default='nanodet'); a=p.parse_args()
    for key in MODELS if a.model=='all' else [a.model]:
        if a.action=='install': install(key)
        elif a.action=='status': print(key, 'verified' if verify(model_path(key),MODELS[key]) else 'not installed or invalid')
        else:
            from PIL import Image
            results=Detector(key).detect(Image.new('RGB',(320,240)),.35)
            print(f'{key}: model loaded and inference completed ({len(results)} detections on blank fixture)')
if __name__=='__main__': main()
