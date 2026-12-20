"""People Organizer package launcher; does not modify data during checks."""
import argparse
import importlib
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys

VERSION = "1.10.11"
APP = Path(__file__).resolve().parent
HOME = Path.home()
TERMUX = str(Path(sys.executable).resolve()).startswith('/data/data/com.termux/files/usr/') or os.environ.get('PREFIX') == '/data/data/com.termux/files/usr'
sys.dont_write_bytecode = True
DEFAULT_FOLDER = Path('/sdcard/Pictures') if TERMUX else HOME / 'Pictures'
FACE = HOME / '.cache/termux-face-grouper'
DB = HOME / '.local/share/people-organizer/library.sqlite3'

def version_tuple(s):
    return tuple(int(x) for x in re.findall(r"\d+", str(s))[:3])

def path_args(parser):
    parser.add_argument('--folder', default=str(DEFAULT_FOLDER), help='Existing authorized image library')
    parser.add_argument('--detector', default=str(FACE/'yunet.onnx'))
    parser.add_argument('--recognizer', default=str(FACE/'sface.onnx'))
    parser.add_argument('--db', default=str(DB))

def check(a):
    failed = False
    def report(ok, label, detail='', required=True):
        nonlocal failed
        print(f"{'OK' if ok else ('FAIL' if required else 'OPTIONAL/WARN')}: {label} {detail}")
        if not ok and required: failed = True
    report(sys.version_info >= (3,10), 'Python', sys.version.split()[0])
    report(True, 'SQLite', sqlite3.sqlite_version)
    for name, minimum in [('numpy',(1,24)),('PIL',(10,)),('cv2',(4,8))]:
        try:
            m=importlib.import_module(name); v=getattr(m,'__version__','unknown')
            report(version_tuple(v)>=minimum, name, str(v))
            if name=='cv2':
                report(all(callable(getattr(m,x,None)) for x in ('FaceDetectorYN_create','FaceRecognizerSF_create')) and hasattr(m,'dnn'), 'OpenCV face and DNN API')
        except Exception as e: report(False,name,str(e))
    folder=Path(a.folder).expanduser()
    report(folder.is_dir() and os.access(folder,os.R_OK|os.X_OK),'Photo folder',str(folder))
    for name, raw in [('YuNet',a.detector),('SFace',a.recognizer)]:
        path=Path(raw).expanduser(); report(path.is_file() and os.access(path,os.R_OK) and path.stat().st_size>0,name,str(path))
    db=Path(a.db).expanduser(); base=db.parent
    while not base.exists() and base!=base.parent: base=base.parent
    report(base.is_dir() and os.access(base,os.W_OK|os.X_OK),'Database parent',str(base))
    try:
        free=shutil.disk_usage(base).free//(1024**2)
        report(free>=500,'Free space',f'{free:,} MiB (training reserve 500 MiB; more may be needed)',False)
    except OSError as e: report(False,'Free space',str(e),False)
    try:
        from object_models import MODELS, model_path, verify
        for k,m in MODELS.items():
            path=model_path(k); report(verify(path,m),m['name'],str(path),False)
    except Exception as e: report(False,'Optional object weights',str(e),False)
    try:
        importlib.import_module('PicImageSearch'); report(True,'Optional PicImageSearch','import works')
    except Exception as e: report(False,'Optional PicImageSearch',str(e),False)
    try:
        from media_repair import decoder_info
        for name, available in decoder_info().items(): report(available, 'Optional repair '+name, required=False)
    except Exception as e: report(False,'Optional media repair',str(e),False)
    print('Read-only check; model presence does not establish successful inference. Run models check all for object inference.')
    return 1 if failed else 0

def run_script(name,args):
    os.execv(sys.executable,[sys.executable,'-B',str(APP/name),*args])

def main(argv=None):
    parser=argparse.ArgumentParser(description='People Organizer — private local photo organizer')
    parser.add_argument('--version',action='version',version='People Organizer '+VERSION)
    sub=parser.add_subparsers(dest='cmd')
    start=sub.add_parser('start',help='Start local server; explicit consent required'); path_args(start)
    start.add_argument('--port',type=int,default=8771)
    start.add_argument('--confirm-consent',action='store_true',help='Confirm consent for authorized local biometric grouping')
    ck=sub.add_parser('check',help='Read-only prerequisite check'); path_args(ck)
    md=sub.add_parser('models',help='Manage optional object models'); md.add_argument('action',choices=['install','status','check']); md.add_argument('model',nargs='?',choices=['nanodet','yolox','all'],default='nanodet')
    bm=sub.add_parser('benchmark',help='Time a verified built-in detector on a synthetic fixture; stop server first'); bm.add_argument('model',choices=['nanodet','yolox']); bm.add_argument('--runs',type=int,choices=range(1,11),default=3)
    pw=sub.add_parser('reset-admin-password',help='Reset local administrator password; stop server first'); pw.add_argument('--db',default=str(DB))
    a=parser.parse_args(argv)
    if a.cmd is None: parser.print_help(); return 0
    if a.cmd=='check': return check(a)
    if a.cmd=='start' and not a.confirm_consent: parser.error('Use --confirm-consent only if the library is authorized for local biometric grouping.')
    if os.geteuid()==0 and (a.cmd in ('start','reset-admin-password') or (a.cmd=='models' and a.action=='install')):
        parser.error('Run as your regular user, not root or sudo.')
    if a.cmd=='benchmark':
        import json
        from model_registry import benchmark
        try: print(json.dumps(benchmark(a.model,a.runs),indent=2)); return 0
        except Exception as e: print(str(e),file=sys.stderr); return 1
    if a.cmd=='models': run_script('object_models.py',[a.action,a.model])
    if a.cmd=='reset-admin-password': run_script('organizer.py',['--reset-admin-password','--db',a.db])
    if a.cmd=='start':
        run_script('organizer.py',['--folder',a.folder,'--detector',a.detector,'--recognizer',a.recognizer,'--db',a.db,'--port',str(a.port),'--confirm-consent'])
    return 0

if __name__=='__main__': sys.exit(main())
