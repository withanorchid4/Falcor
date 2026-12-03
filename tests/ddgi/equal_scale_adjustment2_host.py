"""Second and final update-budget adjustment; no parameter sweep beyond this."""
from pathlib import Path
import subprocess,sys
R=Path(__file__).resolve().parents[2];D=R/'build/equal-scale-gi-20261202'
def cpu(script,*args):subprocess.run([sys.executable,'-I',str(R/'tests/ddgi'/script),*map(str,args)],check=True,timeout=7200)
if __name__=='__main__':
 cpu('equal_scale_calibration_host.py',R/'tests/ddgi/equal_scale_calibration2.json')
 for scene in ('sponza','emerald'):cpu('equal_scale_block_response_score.py',D/'calibration2'/scene,'--block',64)
