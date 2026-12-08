"""Mogwai synthetic VVGI source-semantics smoke. Driven by run_vvgi_sync_qa.py.
Never launches a performance workload; CPU expected results and masks are retained.
"""
import json
import os
from pathlib import Path
from falcor import createPass
cfg=json.loads(Path(os.environ['VVGI_SYNC_CONFIG']).read_text(encoding='utf-8'))
p=createPass('RayTraversalExperiment',dict(enabled=False))
for directory in cfg['fixtures']:
    p.runVVGIQA(directory)
Path(cfg['completion']).write_text(json.dumps(dict(completed=True,fixtures=cfg['fixtures'])),encoding='utf-8')
print('VVGI_SYNC_GPU_QA_COMPLETED',flush=True)
exit()
