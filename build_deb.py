#!/usr/bin/env python3
"""Build platform-specific, unsigned .deb files from this application source.
Requires Python 3.10+ and dpkg-deb. No network or root required.
"""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

SRC=Path(__file__).resolve().parent
VERSION='1.10.11-1'
TARGETS={
 'debian':('/usr','python3','python3 (>= 3.10), python3-numpy (>= 1.24), python3-pil (>= 10), python3-opencv (>= 4.8), ca-certificates'),
 'termux':('/data/data/com.termux/files/usr','python','python (>= 3.10), python-numpy (>= 1.24), python-pillow (>= 10), opencv-python (>= 4.8), python-opencv-python, ca-certificates'),
}
MODULES=('media_repair.py','scan_failures.py','resources.py','diagnostics.py','admin_auth.py','cleanup.py','dataset_plan.py','demo_data.py','file_manager.py','object_models.py','model_registry.py','objects.py','organizer.py','po_cli.py','provenance.py','source_metadata.py','training.py','requirements.txt','requirements-search.txt','start.sh')
DOCS=('README.md','PACKAGE-INSTALL.md','RELEASE-VERIFICATION.txt')

def build(platform,output):
    prefix,python,depends=TARGETS[platform]; rel=prefix.lstrip('/')
    with tempfile.TemporaryDirectory(prefix='po-package-') as td:
        root=Path(td)/'pkg'; app=root/rel/'lib/people-organizer'; app.mkdir(parents=True)
        for filename in MODULES: shutil.copyfile(SRC/filename,app/filename)
        (app/'start.sh').chmod(0o755)
        shutil.copytree(SRC/'static',app/'static')
        docs=root/rel/'share/doc/people-organizer'; docs.mkdir(parents=True)
        for filename in DOCS: shutil.copyfile(SRC/filename,docs/filename)
        (docs/'copyright').write_text('Developer/distributor: Sean Ax <axxxlabs@gmail.com>\nOrange County, California, USA\n\nThe release does not declare a new application license. Third-party dependencies and external model files retain their respective upstream licenses; no model weights or dependency binaries are bundled.\n')
        binpath=root/rel/'bin/people-organizer'; binpath.parent.mkdir(parents=True)
        binpath.write_text(f'#!{prefix}/bin/{python}\nimport sys\nfrom pathlib import Path\nsys.dont_write_bytecode=True\nsys.path.insert(0,str(Path(__file__).resolve().parent.parent / "lib/people-organizer"))\nfrom po_cli import main\nsys.exit(main())\n'); binpath.chmod(0o755)
        # No maintainer scripts: dpkg only manages application files, not home data.
        files=sorted(x for x in root.rglob('*') if x.is_file()); size=sum((x.stat().st_size+1023)//1024 for x in files)
        control=root/'DEBIAN'; control.mkdir()
        (control/'control').write_text(f'''Package: people-organizer
Version: {VERSION}
Section: graphics
Priority: optional
Architecture: all
Maintainer: Sean Ax <axxxlabs@gmail.com>
Installed-Size: {size}
Depends: {depends}
Description: Local photo organization and recognition WebUI
 Private photo library with local object detection, consented grouping,
 review tools, file management and object/scene classifier training.
 Model files are installed separately. Application data stays in the user's
 home directory. This package targets {platform}.
''')
        (control/'md5sums').write_text(''.join(f'{hashlib.md5(x.read_bytes()).hexdigest()}  {x.relative_to(root)}\n' for x in files))
        # Normalize permissions regardless of caller's umask.
        for x in root.rglob('*'):
            x.chmod(0o755 if x.is_dir() or x==binpath or x==app/'start.sh' else 0o644)
        target=output/f'people-organizer_{VERSION}_{platform}_all.deb'
        subprocess.run(['dpkg-deb','--root-owner-group','-Zgzip','--build',str(root),str(target)],check=True)
        return target

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--target',choices=['debian','termux','all'],default='all');p.add_argument('--output',type=Path,default=Path.cwd());a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    for platform in TARGETS if a.target=='all' else [a.target]: print(build(platform,a.output))
