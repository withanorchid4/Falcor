"""Build a compact CPU-only summary from all eight existing Nsight exports."""
from pathlib import Path
import json
import runpy
R=Path(__file__).resolve().parents[2]
root=R/'build/four-gi-scenes-20261202/nsight'
parser=runpy.run_path(str(R/'tests/ddgi/capture_four_gi_nsight.py'))['parse_capture']
out={}
for scene in ('sponza','emerald'):
    out[scene]={}
    for method in ('worldcache','sharc','kajiya','amdgi12'):
        directory=root/scene/method
        value=parser(directory)
        out[scene][method]=value
(root/'all-scenes-summary.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print('Summarized',sum(len(v) for v in out.values()),'captures')
