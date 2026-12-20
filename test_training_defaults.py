import json, zipfile, unittest
from unittest.mock import patch
from pathlib import Path
import test_training
from organizer import Library
from test_organizer import SyntheticEngine
from training import TrainingCenter
from demo_data import DEMO_LABELS

class DefaultsTests(unittest.TestCase):
    setUp=test_training.TrainingTests.setUp
    ds=test_training.TrainingTests.ds
    raw=test_training.TrainingTests.raw
    def test_demo_workflow(self):
        t=self.t; result=t.demo({});ds=result['demo_dataset'];self.assertEqual(result['samples'],20)
        self.assertEqual(t.demo({})['demo_dataset'],ds)
        counts=t.list_samples(ds)['counts'];self.assertEqual(sum(r['n'] for r in counts),20)
        self.assertEqual({r['label'] for r in counts},set(DEMO_LABELS));self.assertTrue(all(r['n']==r['reviewed'] for r in counts))
        r=t.train({'dataset':ds});self.assertEqual(r['metrics']['train_count'],12);self.assertEqual(r['metrics']['validation_count'],4);self.assertEqual(r['metrics']['test_reserved'],4)
        self.assertEqual(t.evaluate({'dataset':ds,'model':r['model']})['evaluated'],4)
        with self.assertRaisesRegex(ValueError,'cannot be activated'):t.model_action({'model':r['model'],'operation':'activate'})
        with self.assertRaisesRegex(ValueError,'must stay'):t.evaluate({'dataset':self.ds(),'model':r['model']})
        e=t.export({'dataset':ds});self.assertEqual(e['samples'],20)
        with zipfile.ZipFile(e['export']) as z:self.assertIsNone(z.testzip());self.assertEqual(json.loads(z.read('dataset.json'))['dataset']['source'],'demo')
        self.lib.reset_library({'confirm':'RESET DATABASE'});self.assertEqual(t.overview()['datasets'][-1]['samples'],20)
    def test_paths_and_forms_persist(self):
        t=self.t;ds=self.ds();y=self.root/'yunet.onnx';s=self.root/'sface.onnx';y.write_bytes(b'y');s.write_bytes(b's')
        t.record_model_paths([y,s]);paths={m['key']:m for m in t.overview()['model_paths']};self.assertEqual(paths['yunet']['path'],str(y));self.assertTrue(paths['sface']['present']);self.assertIn('nanodet',paths);self.assertIn('yolox',paths)
        root=t.import_dir/'example';(root/'tool').mkdir(parents=True);(root/'tool'/'x.png').write_bytes(self.raw(17));d={'dataset':ds,'authorized':True,'mode':'folders','root':str(root),'split':'train','limit':8,'classes':['tool']};t.import_job(d)
        t2=TrainingCenter(self.lib);o=t2.overview();self.assertEqual(o['forms'][str(ds)]['import']['root'],str(root));self.assertEqual(o['forms'][str(ds)]['import']['classes'],['tool']);self.assertEqual(o['forms'][str(ds)]['import']['limit'],8)
        self.assertEqual(next(x for x in o['model_paths'] if x['key']=='sface')['path'],str(s));self.assertTrue(Path(o['import_dir']).is_dir())
        # Authorization is never persisted as a pre-checked form value.
        self.assertNotIn('authorized',o['forms'][str(ds)]['import'])
    def test_preflight_keeps_job_idle(self):
        ds=self.ds();t=self.t
        for d in ({'action':'import','dataset':ds,'authorized':True,'mode':'folders','root':''},{'action':'import','dataset':ds,'authorized':True,'mode':'folders','root':str(t.import_dir)},{'action':'export','dataset':ds},{'action':'train','dataset':ds}):
            with self.assertRaises(ValueError):t.action(d)
            self.assertFalse(t.status['running'])
        self.assertEqual(t.overview()['forms'],{})
    def test_demo_rejects_real_import(self):
        ds=self.t.demo({})['demo_dataset'];root=self.root/'sample';(root/'tool').mkdir(parents=True);(root/'tool'/'x.png').write_bytes(self.raw(99))
        with self.assertRaisesRegex(ValueError,'synthetic demo'):self.t.action({'action':'import','dataset':ds,'authorized':True,'mode':'folders','root':str(root)})
    def test_demo_low_space_and_cancel(self):
        t=self.t;t.cache=1
        with self.assertRaisesRegex(ValueError,'storage limit'):t.demo({})
        self.assertFalse(t.overview()['datasets'])
        t.cache=700*1024**2;t.stop.set();self.assertTrue(t.demo({})['stopped']);self.assertFalse(t.overview()['datasets'])
