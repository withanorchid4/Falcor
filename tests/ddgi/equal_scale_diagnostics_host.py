"""Separate instrumented diagnostic capture, serial and excluded from timers."""
from pathlib import Path
import subprocess,sys,json,os
R=Path(__file__).resolve().parents[2];D=R/'build/equal-scale-gi-20261202';c=json.loads((R/'tests/ddgi/equal_scale_selected_config.json').read_text(encoding='utf-8'))
for s in c['scenes']:
 env=dict(os.environ);env.update(EQ_DIAG_OUTPUT=str(D/'diagnostics'/s['id']),GI_BENCH_SCENE=s['path'],GI_BENCH_SUN=s['sun'],EQ_STATIC_PROPERTIES=json.dumps(c['properties'][s['id']]))
 cmd=[str(R/'build/windows-vs2022/bin/Release/Mogwai.exe'),'--headless','--width=1920','--height=1080','--script='+str(R/'tests/ddgi/equal_scale_diagnostics.py'),'--logfile='+str(D/('diagnostics-'+s['id']+'.log'))]
 with (D/('diagnostics-'+s['id']+'-console.log')).open('w',encoding='utf-8') as log:result=subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=1800)
 if result.returncode:raise RuntimeError((s['id'],result.returncode))
 print(s['id'],'diagnostics complete',flush=True)
