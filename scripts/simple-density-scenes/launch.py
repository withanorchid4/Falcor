"""Explicit GPU launch; coordinate GPU availability before running (prepare.py is CPU only)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--output',type=Path,default=ROOT/'build/simple-density-scenes-1203')
p.add_argument('--scale',choices=('sponza','square'),default='sponza')
p.add_argument('--count',type=int,default=256)
p.add_argument('--motion',action='store_true')
p.add_argument('--smoke',action='store_true')
p.add_argument('--print-command',action='store_true')
p.add_argument('--smoke-timeout',type=float,default=180,help='Fail-closed smoke timeout in seconds; interactive is unlimited')
a=p.parse_args()
if not 1<=a.count<=1024:raise ValueError('Count must be 1..1024')
out=a.output.resolve()
manifest=json.loads((out/'manifest.json').read_text())
for name,expected in manifest['sha256'].items():
    if hashlib.sha256(Path(name).read_bytes()).hexdigest()!=expected:raise RuntimeError('Source/runtime fingerprint drift: '+name)
cmd=[str(out/'runtime/Mogwai.exe'),'--script',str(HERE/'viewer.py'),'--width','1280','--height','720']
if a.smoke:cmd.append('--headless')
if a.smoke_timeout<=0:raise ValueError('Smoke timeout must be positive')
if a.print_command:print(subprocess.list2cmdline(cmd));raise SystemExit
runs=out/'runs';runs.mkdir(exist_ok=True)
run=Path(tempfile.mkdtemp(prefix='smoke-' if a.smoke else 'interactive-',dir=runs));cwd=run/'cwd';cwd.mkdir();captures=run/'captures';captures.mkdir()
config=run/'config.json';config.write_text(json.dumps(dict(scale=a.scale,count=a.count,motion=a.motion)))
e=os.environ.copy();e.update(SIMPLE_DENSITY_REPO=str(ROOT),SIMPLE_DENSITY_OUTPUT=str(out),SIMPLE_DENSITY_CONFIG=str(config),SIMPLE_DENSITY_SMOKE=str(int(a.smoke)),SIMPLE_DENSITY_CAPTURE_DIR=str(captures))
(run/'command.json').write_text(json.dumps(dict(command=cmd,cwd=str(cwd),initial=dict(scale=a.scale,count=a.count,motion=a.motion)),indent=2))
print(run,flush=True)
with (run/'stdout.log').open('w',encoding='utf-8') as log:
    try:
        completed=subprocess.run(cmd,cwd=cwd,env=e,stdout=log,stderr=subprocess.STDOUT,timeout=a.smoke_timeout if a.smoke else None)
    except subprocess.TimeoutExpired:
        (run/'exit-code.txt').write_text('TIMEOUT')
        (run/'failure.json').write_text(json.dumps({'status':'FAIL_TIMEOUT','seconds':a.smoke_timeout}))
        raise
(run/'exit-code.txt').write_text(str(completed.returncode));completed.check_returncode()
if a.smoke:
    marker=captures/'smoke-complete.json'
    cases=('sponza-64','sponza-1024','square-64','square-1024')+tuple(scale+'-motion64-time'+str(seconds) for scale in ('sponza','square') for seconds in (0,2,8))
    missing=[case for case in cases if not any(f.stat().st_size>0 for f in captures.glob(case+'*.png'))]
    if not marker.is_file() or missing:
        (run/'failure.json').write_text(json.dumps({'status':'FAIL_INCOMPLETE_CAPTURES','missing':missing,'completionMarker':marker.is_file()}))
        raise RuntimeError('Smoke did not complete all PNG captures; see '+str(run))
    from PIL import Image
    import numpy as np
    readback=json.loads((captures/'motion-readback.json').read_text())
    if len(readback)!=6:raise RuntimeError('Missing motion readback rows')
    for row in readback:
        if row['camera']!=row['fixedCamera']:raise RuntimeError('Motion changed camera')
        if row['time']!=row['requestedTime']:raise RuntimeError('Clock time readback mismatch')
        # stats is actual Scene::getSceneStats serialized by the runtime.
        stats=row['stats']
        if stats['meshInstanceCount']!=64 or stats['instancedTriangleCount']!=768:
            raise RuntimeError('Actual scene geometry count mismatch: '+str(stats))
    image_checks=[]
    for scale in ('sponza','square'):
        images=[]
        for seconds in (0,2,8):
            files=list(captures.glob(scale+'-motion64-time'+str(seconds)+'*.png'))
            if len(files)!=1:raise RuntimeError('Expected exactly one motion output PNG')
            images.append(np.array(Image.open(files[0]).convert('RGBA')))
        period_equal=bool(np.array_equal(images[0],images[2]));moved=bool(not np.array_equal(images[0],images[1]))
        image_checks.append(dict(scale=scale,time0Equals8=period_equal,time0Differs2=moved))
        if not period_equal or not moved:raise RuntimeError('Motion replay image comparison failed: '+str(image_checks[-1]))
    (run/'motion-image-checks.json').write_text(json.dumps(image_checks,indent=2))
    (run/'smoke-result.json').write_text(json.dumps({'status':'PASS_CAPTURE_COMPLETION','note':'Image content and interactive controls still require review','cases':list(cases)},indent=2))
