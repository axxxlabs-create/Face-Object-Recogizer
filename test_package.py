import os, sys, tempfile, unittest, subprocess
from pathlib import Path

APP=Path(__file__).resolve().parent
class PackageCLITest(unittest.TestCase):
    def run_cli(self,*args,home):
        env=dict(os.environ,HOME=str(home),PYTHONDONTWRITEBYTECODE='1');env.pop('PREFIX',None)
        return subprocess.run([sys.executable,str(APP/'po_cli.py'),*args],env=env,capture_output=True,text=True,timeout=30)
    def test_version_and_consent_required(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_cli('--version',home=d).stdout.strip(),'People Organizer 1.10.11')
            r=self.run_cli('start',home=d);self.assertNotEqual(r.returncode,0);self.assertIn('--confirm-consent',r.stderr)
            self.assertEqual(list(Path(d).iterdir()),[])
    def test_check_missing_and_present_without_writes(self):
        with tempfile.TemporaryDirectory() as d:
            r=self.run_cli('check',home=d);self.assertEqual(r.returncode,1);self.assertIn('FAIL: Photo folder',r.stdout);self.assertEqual(list(Path(d).iterdir()),[])
            h=Path(d);(h/'Pictures').mkdir(); f=h/'.cache/termux-face-grouper';f.mkdir(parents=True);(f/'yunet.onnx').write_bytes(b'fixture');(f/'sface.onnx').write_bytes(b'fixture')
            before=set(h.rglob('*'));r=self.run_cli('check',home=d);self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertIn('OK: YuNet',r.stdout);self.assertIn('OK: SFace',r.stdout);self.assertIn('OPTIONAL/WARN: NanoDet',r.stdout);self.assertEqual(set(h.rglob('*')),before)
    def test_models_status_no_download(self):
        with tempfile.TemporaryDirectory() as d:
            r=self.run_cli('models','status','all',home=d);self.assertEqual(r.returncode,0,r.stderr);self.assertIn('nanodet not installed or invalid',r.stdout);self.assertIn('yolox not installed or invalid',r.stdout);self.assertEqual(list(Path(d).iterdir()),[])
