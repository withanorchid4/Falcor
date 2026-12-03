"""Execute selected static configurations and per-backend Nsight captures serially."""
from pathlib import Path
import sys,subprocess,json
R=Path(__file__).resolve().parents[2]
selected=R/'tests/ddgi/equal_scale_selected_config.json';trace=R/'tests/ddgi/equal_scale_nsight_config.json'
s=json.loads(selected.read_text(encoding='utf-8'));n=json.loads(trace.read_text(encoding='utf-8'));n['properties']=s['properties'];trace.write_text(json.dumps(n,indent=2),encoding='utf-8')
def cpu(script,*args):subprocess.run([sys.executable,'-I',str(R/'tests/ddgi'/script),*map(str,args)],check=True,timeout=10800)
cpu('equal_scale_static_host.py',selected)
cpu('capture_four_gi_nsight.py',trace)
cpu('equal_scale_finalize.py')
cpu('equal_scale_integrity.py')
cpu('equal_scale_diagnostics_host.py')
