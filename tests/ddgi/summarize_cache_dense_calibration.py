"""CPU summary of WC reference and SHaRC/Kajiya calibration directories."""
from pathlib import Path
import argparse,json
R=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args()
rows=[]
wc=R/'build/wc-dense-convergence-20261203/run64/metrics.json'
if wc.exists():
 d=json.loads(wc.read_text(encoding='utf-8'));rows.append({'method':'worldcache','source':str(wc),'candidate_t90':d['convergence']['observed_crossing_frames'],'qualified_t90':d['convergence']['t90_frames'],'reasons':d['convergence']['reasons'],'precision_ratio':d['precision_floor_over_amplitude'],'endpoint_ratio':d['late256_drift_over_amplitude']})
for path in sorted(a.root.glob('*/metrics.json')):
 d=json.loads(path.read_text(encoding='utf-8'));c=d['config']
 if c.get('diagnostic'):continue
 rows.append({'method':c.get('method'),'budget':c.get('budget'),'source':str(path),'candidate_t90':d['convergence']['observed_crossing_frames'],'qualified_t90':d['convergence']['t90_frames'],'reasons':d['convergence']['reasons'],'precision_ratio':d['precision_floor_over_amplitude'],'endpoint_ratio':d['late256_drift_over_amplitude']})
out={'reference_candidate_frames':63,'reference_qualified':False,'target_range_frames':[55,75],'metric':'Each method persistent cache contribution, normalized to own old/new endpoints. Kajiya excludes instantaneous local direct.','runs':rows}
(a.root/'summary.json').write_text(json.dumps(out,indent=2),encoding='utf-8');print(json.dumps(out,indent=2))
