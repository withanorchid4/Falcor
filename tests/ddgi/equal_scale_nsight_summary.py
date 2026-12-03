"""Parse finished equal-scale Nsight captures without GPU work."""
from pathlib import Path
import json,runpy
R=Path(__file__).resolve().parents[2];root=R/'build/equal-scale-gi-20261202/nsight'
parse=runpy.run_path(str(R/'tests/ddgi/capture_four_gi_nsight.py'))['parse_capture']
result={s:{m:parse(root/s/m) for m in ('worldcache','sharc','kajiya','amdgi12')} for s in ('sponza','emerald')}
(root/'all-scenes-summary.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print('Parsed eight equal-scale GPU traces')
