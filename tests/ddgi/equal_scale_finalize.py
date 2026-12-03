"""CPU scoring/audits after static GPU runs; no new reference work."""
from pathlib import Path
import json,sys,subprocess
R=Path(__file__).resolve().parents[2];D=R/'build/equal-scale-gi-20261202'
base=R/'build/four-gi-scenes-20261202'
def cpu(script,*args):subprocess.run([sys.executable,'-I',str(R/'tests/ddgi'/script),*map(str,args)],check=True,timeout=1800)
for scene in ('sponza','emerald'):
 if scene=='sponza':
  ref=R/'build/cache-experiment-directional50-unifiedfg-20261201/sponza/captures';tag='pt-base-a-65536';normal='mask-base';meta=R/'tests/ddgi/four_gi_reference_sponza.json';extra=[]
 else:
  ref=base/'emerald-reference-r2';tag='reference-final';normal='reference-mask';meta=ref/'complete.json';extra=['--reference-position',ref/(normal+'.Visibility.posW.0.exr')]
 if not (D/'static'/scene/'scene-metrics.json').is_file():
  cpu('score_four_gi_scenes.py',D/'static'/scene,'--reference',ref/(tag+'.Accumulate.output.0.exr'),'--reference-normal',ref/(normal+'.Visibility.normW.0.exr'),'--reference-meta',meta,*extra)
 cpu('equal_scale_geometry_audit.py',D/'static'/scene)
cpu('equal_scale_nsight_summary.py')
cpu('make_equal_scale_report.py')
