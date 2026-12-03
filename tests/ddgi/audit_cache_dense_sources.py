"""Capture provenance for actual deployed SHaRC headers and dense evaluator."""
from pathlib import Path
import json,hashlib
R=Path(__file__).resolve().parents[2];O=R/'build/cache-dense-calibration-20261203';records={}
for label,directory in [('actual_sdk',R/'build/windows-vs2022/_deps/sharc-src/include'),('deployed_sdk',R/'build/windows-vs2022/bin/Release/shaders/SHARC'),('external_reference',R/'external/sharc/include')]:
 records[label]={str(p.relative_to(directory)):hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.rglob('*') if p.is_file()}
O.mkdir(parents=True,exist_ok=True);(O/'sdk-provenance.json').write_text(json.dumps(records,indent=2),encoding='utf-8');print('Recorded actual/deployed/reference SDK header hashes')
