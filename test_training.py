import io,json,tempfile,unittest,zipfile,hashlib,csv
from pathlib import Path
from PIL import Image
import numpy as np
from organizer import Library
from test_organizer import SyntheticEngine
from dataset_plan import make_plan
from training import CACHE,sha

class TrainingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.folder=self.root/'photos';self.folder.mkdir()
        self.lib=Library(self.root/'db.sqlite',self.folder,SyntheticEngine());self.t=self.lib.training
    def ds(self,task='classifier',source='local'):
        return self.t.create({'name':'Test objects','source':source,'task':task,'authorized':True,'rights':'Synthetic fixture'})['id']
    def raw(self,seed,cls=0):
        rng=np.random.default_rng(seed);a=rng.integers(0,100,(48,48,3),dtype=np.uint8);a[:,:,cls]+=140
        b=io.BytesIO();Image.fromarray(a).save(b,'PNG');return b.getvalue()
    def populate(self,d):
        for cls,lab in enumerate(['tool','container']):
            for i,s in enumerate(['train','train','train','val','test']):
                self.t.add(d,self.raw(100*cls+i,cls),lab,s,s,reviewed=True)
    def test_train_evaluate_activate_and_reset(self):
        d=self.ds();self.populate(d);r=self.t.train({'dataset':d});m=r['model'];self.assertEqual(r['metrics']['train_count'],6);self.assertEqual(r['metrics']['validation_count'],2);self.assertEqual(r['metrics']['test_reserved'],2)
        self.assertEqual(self.t.evaluate({'model':m,'dataset':d})['evaluated'],2)
        self.t.model_action({'model':m,'operation':'activate'});self.assertEqual(self.t.overview()['datasets'][0]['active'],m)
        # Save predictions against a stable library photo digest.
        p=self.folder/'object.png';p.write_bytes(self.raw(333));self.lib.import_photo(p)
        pred=self.t.predict({'photo':1,'authorized':True})['results'][0];self.assertEqual(len(self.t.tagged(m,pred['label'])),1)
        newer=self.t.train({'dataset':d})['model'];self.t.model_action({'model':newer,'operation':'activate'});self.t.model_action({'model':m,'operation':'activate'})
        self.lib.reset_library({'confirm':'RESET DATABASE'});self.assertEqual(len(self.t.overview()['models']),2);self.assertEqual(self.t.overview()['datasets'][0]['samples'],10);self.assertTrue(p.exists())
    def test_duplicate_and_split_guard(self):
        a=self.ds();b=self.ds();raw=self.raw(3);self.t.add(a,raw,'tool','train','train');self.assertTrue(self.t.add(a,raw,'tool','test')['duplicate'])
        with self.assertRaisesRegex(ValueError,'split conflict'):self.t.add(b,raw,'tool','test','test')
        self.assertEqual(self.t.add(b,raw,'tool','auto')['split'],'train')
        with self.assertRaisesRegex(ValueError,'split conflict'):self.t.add(b,raw,'tool','test','test',crop=[0,0,.5,.5])
    def test_review_import_and_export(self):
        d=self.ds('detector');root=self.root/'subset';root.mkdir();p=root/'object.png';p.write_bytes(self.raw(7))
        ann=self.root/'a.json';ann.write_text(json.dumps({'categories':[{'id':19,'name':'drill'}],'images':[{'id':5,'file_name':'object.png','width':48,'height':48}],'annotations':[{'image_id':5,'category_id':19,'bbox':[12,12,24,24]}]}))
        self.t.import_job({'dataset':d,'authorized':True,'mode':'coco','root':str(root),'annotations':str(ann),'split':'train','limit':100});rows=self.t.list_samples(d)['rows'];self.assertEqual(len(rows),1);self.assertFalse(rows[0]['reviewed'])
        with self.assertRaises(ValueError):self.t.export({'dataset':d})
        self.t.review({'id':rows[0]['id'],'authorized':True,'label':'drill','boxes':rows[0]['boxes']});out=self.t.export({'dataset':d})
        with zipfile.ZipFile(out['export']) as z:
            self.assertIsNone(z.testzip());self.assertEqual(z.read(f'labels/train/{rows[0]["id"]}.txt').decode(),'0 0.50000000 0.50000000 0.50000000 0.50000000');self.assertEqual(json.loads(z.read('annotations/train.json'))['categories'],[{'id':1,'name':'drill'}]);
            for line in z.read('checksums.sha256').decode().splitlines():h,n=line.split('  ',1);self.assertEqual(sha(z.read(n)),h)
    def test_guardrails(self):
        with self.assertRaises(ValueError):self.t.create({'name':'x','source':'local','task':'classifier','rights':'x'})
        with self.assertRaises(ValueError):self.ds('classifier','objects365')
        d=self.ds();self.t.cache=1
        with self.assertRaises(ValueError):self.t.add(d,self.raw(5),'tool')
        self.t.cache=CACHE
        with self.assertRaises(ValueError):self.t.add(d,self.raw(5),'face')
        with self.assertRaises(ValueError):self.t.train({'dataset':d})
        self.t.status['running']=True
        with self.assertRaises(ValueError):self.lib.reset_library({'confirm':'RESET DATABASE'})
        with self.assertRaises(ValueError):self.lib.start_scan()
    def test_evaluation_uses_test_only(self):
        d=self.ds();self.populate(d);m=self.t.train({'dataset':d})['model'];e=self.ds('evaluation','coco');self.t.add(e,self.raw(0),'tool','train','train',reviewed=True)
        with self.assertRaises(ValueError):self.t.evaluate({'model':m,'dataset':e})
        self.t.add(e,self.raw(66),'tool','test','test',reviewed=True);self.assertEqual(self.t.evaluate({'model':m,'dataset':e})['evaluated'],1)
    def test_plan(self):
        c=self.root/'classes.csv';c.write_text('/m/drill,Drill\n');a=self.root/'boxes.csv';a.write_text('ImageID,LabelName,XMin,XMax,YMin,YMax,IsGroupOf,IsDepiction\n0123456789abcdef,/m/drill,0.1,0.5,0.2,0.6,0,0\n');m=self.root/'meta.csv';m.write_text('ImageID,Subset,OriginalURL,OriginalLandingURL,Author,License,OriginalSize,OriginalMD5,Rotation\n0123456789abcdef,train,https://example.org/i.jpg,https://example.org/i,A,CC BY,1234,,0\n')
        plan=make_plan(c,a,m,['Drill'],'train',1);self.assertEqual(plan['estimated_original_bytes'],1234);self.assertFalse(plan['images'][0]['license_verified']);self.assertEqual(plan['images'][0]['boxes'][0]['label'],'Drill')
    def test_unreviewed_download_not_attempted(self):
        d=self.ds('detector','openimages');p=self.root/'plan.json';p.write_text(json.dumps({'source':'openimages-v7','images':[{'split':'train','id':'0123456789abcdef','license_verified':False}]}));r=self.t.download_job({'authorized':True,'dataset':d,'plan':str(p),'limit':1,'budget':1});self.assertEqual(r['downloaded_bytes'],0)

if __name__=='__main__':unittest.main()
