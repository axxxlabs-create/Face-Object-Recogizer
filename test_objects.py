import tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import numpy as np
from organizer import Library
from test_organizer import SyntheticEngine
from object_models import LABELS,decode_nano,decode_yolox,MODELS,verify

class FakeDetector:
    def __init__(self,key): self.key=key
    def detect(self,image,confidence):
        return [{'label':'cat','score':.8,'box':[.1,.2,.3,.4]}] if image.getpixel((0,0))[0]>100 and confidence<=.8 else []

class ObjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.folder=self.root/'photos'; self.folder.mkdir()
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine())
        for i,color in enumerate([(255,0,0),(0,255,0)]):
            p=self.folder/f'{i}.png'; Image.new('RGB',(48,48),color).save(p);self.lib.import_photo(p)
        self.fake=self.root/'fake';self.fake.touch()
        self.addCleanup(patch.stopall);patch('objects.model_path',return_value=self.fake).start();patch('objects.Detector',FakeDetector).start()
    def scan(self,**kw):
        result=self.lib.start_objects({'model':'nanodet','threshold':35,**kw});deadline=time.monotonic()+5
        while self.lib.object_status['running'] and time.monotonic()<deadline:time.sleep(.01)
        self.assertFalse(self.lib.object_status['running']); self.assertEqual(self.lib.object_status['errors'],0);return result
    def test_catalog_and_resume(self):
        self.assertEqual(self.scan()['total'],2);self.assertEqual(self.scan()['total'],0)
        d=self.lib.object_catalog('nanodet');self.assertEqual(d['scanned'],2);self.assertEqual(d['tags'],[{'label':'cat','photos':1}]);self.assertEqual(self.lib.object_catalog('nanodet','cat')['count'],1);self.assertEqual(self.lib.object_catalog('nanodet','__none__')['count'],1)
        self.assertEqual(self.lib.object_detail(1)['runs'][0]['detections'][0]['label'],'cat')
    def test_gallery_regions_filtered_by_model_and_category(self):
        self.scan();self.scan(model='yolox')
        import json
        with self.lib.write() as c:
            c.execute('INSERT INTO object_detections(photo_id,model,label,score,box) VALUES(?,?,?,?,?)',(1,'nanodet','dog',.7,json.dumps([.4,.3,.2,.2])))
            c.execute('INSERT INTO object_detections(photo_id,model,label,score,box) VALUES(?,?,?,?,?)',(1,'nanodet','cat',.6,json.dumps([.6,.5,.2,.2])))
        rows=self.lib.object_catalog('nanodet','cat')['rows']
        self.assertEqual(len(rows),1);self.assertEqual([r['label'] for r in rows[0]['detections']],['cat','cat'])
        self.assertEqual(rows[0]['detections'][0]['box'],[.1,.2,.3,.4]);self.assertEqual(rows[0]['detections'][0]['score'],.8)
        allrows=self.lib.object_catalog('nanodet')['rows'];self.assertEqual(len(next(r for r in allrows if r['id']==1)['detections']),3)
        self.assertEqual(len(self.lib.object_catalog('yolox','cat')['rows'][0]['detections']),1)
        self.assertEqual(self.lib.object_catalog('nanodet','__none__')['rows'][0]['detections'],[])
        self.assertEqual(self.lib.object_catalog('nanodet','cat',100)['rows'],[])
    def test_threshold_and_models(self):
        self.scan();self.scan(threshold=90);self.assertFalse(self.lib.object_catalog('nanodet')['tags']);self.scan(model='yolox');self.assertEqual(len(self.lib.object_detail(1)['runs']),2)
        self.assertEqual(self.lib.object_catalog('yolox','cat')['count'],1)
    def test_one_and_force(self):
        self.scan(photo_id=1);self.assertEqual(self.lib.object_catalog('nanodet')['scanned'],1);self.assertEqual(self.scan()['total'],1);self.assertEqual(self.scan(force=True)['total'],2)
    def test_move_trash_and_purge_records(self):
        self.scan()
        with self.lib.write() as c: c.execute("UPDATE photos SET filename='new/0.png' WHERE id=1")
        self.assertEqual(self.lib.object_catalog('nanodet','cat')['rows'][0]['filename'],'new/0.png')
        with self.lib.write() as c: c.execute("UPDATE photos SET trash_from='new/0.png' WHERE id=1")
        self.assertEqual(self.lib.object_catalog('nanodet','cat')['count'],0)
        with self.lib.write() as c: c.execute('DELETE FROM photos WHERE id=1');self.assertEqual(c.execute('SELECT COUNT(*) FROM object_detections').fetchone()[0],0)
    def test_reset_cascade(self):
        self.scan();self.lib.reset_library({'confirm':'RESET DATABASE'});self.assertEqual(self.lib.object_catalog('nanodet')['scanned'],0)
    def test_mutual_exclusion(self):
        self.lib.status['running']=True
        with self.assertRaises(ValueError):self.lib.start_objects({'model':'nanodet'})
        self.lib.status['running']=False;self.lib.object_status['running']=True
        with self.assertRaises(ValueError):self.lib.start_scan()
        with self.assertRaises(ValueError):self.lib.reset_library({'confirm':'RESET DATABASE'})
    def test_invalid_input(self):
        for d in ({'model':'bad'},{'model':'nanodet','threshold':100},{'model':'nanodet','photo_id':True},{'model':'nanodet','force':'yes'}):
            with self.assertRaises(ValueError):self.lib.start_objects(d)
        with self.assertRaises(ValueError):self.lib.object_catalog('nanodet','bad label')
    def test_decode(self):
        self.assertEqual(len(LABELS),80)
        score=np.zeros((1,52*52,80),np.float32);score[0,0,15]=.8;reg=np.zeros((1,52*52,32),np.float32)
        boxes,scores=decode_nano([reg,score]);self.assertEqual(boxes.shape,(2704,4));self.assertEqual(scores.shape,(2704,80));self.assertAlmostEqual(float(scores[0,15]),.8)
        y=np.zeros((1,8400,85),np.float32);y[0,0,4]=.5;y[0,0,20]=.8;boxes,scores=decode_yolox([y]);self.assertEqual(boxes.shape,(8400,4));self.assertAlmostEqual(float(scores[0,15]),.4)
    def test_checksum(self):
        self.assertFalse(verify(self.fake,MODELS['nanodet']));self.assertTrue(all(len(m['sha'])==64 for m in MODELS.values()))
