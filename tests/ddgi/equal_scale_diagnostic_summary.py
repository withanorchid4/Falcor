"""Summarize instrumented key requests and update counters; never timing data."""
from pathlib import Path
import json,statistics
R=Path(__file__).resolve().parents[2];D=R/'build/equal-scale-gi-20261202';result={}
for scene in ('sponza','emerald'):
 raw=json.loads((D/'diagnostics'/scene/'complete.json').read_text(encoding='utf-8'));result[scene]={}
 for method,run in raw.items():
  samples=run['samples'];hist={str(l):statistics.mean(s.get('commonRequestedLevel'+str(l),0) for s in samples) for l in range(33)}
  hist={k:v for k,v in hist.items() if v};total=sum(hist.values())
  selected={}
  for key in ('kajiyaTracingActive','kajiyaReady','kajiyaAccessibilityRays','kajiyaValidationRays','kajiyaFreshRays','kajiyaBoundedMisses','kajiyaAllocationFailures','amdGI12PrimaryVisibility','amdGI12SecondaryVisibility','amdGI12ShadowRays','amdGI12LiveTiles','amdGI12HashOverflow','amdGI12CacheHits','sharcQueries','sharcHits'):
   if key in samples[0]:selected[key]=statistics.mean(s[key] for s in samples)
  result[scene][method]={'mean_key_requests_per_frame':total,'request_weighted_level_histogram':hist,'mean_counters':selected,'note':'Actual request call sites differ across algorithms; not unique resident cells. Diagnostics excluded from formal timing.'}
(D/'diagnostic-summary.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
