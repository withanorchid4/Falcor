"""Run the two authorized baseline calibration methods sequentially (no PT)."""
from pathlib import Path
import subprocess,sys
R=Path(__file__).resolve().parents[2];D=R/'build/cache-dense-calibration-20261203'
for method in ('sharc','kajiya'):
 command=[sys.executable,'-I',str(R/'tests/ddgi/run_cache_dense_calibration.py'),'--method',method,'--output',str(D/(method+'-default'))]
 subprocess.run(command,check=True,timeout=7200)
 print(method,'baseline complete',flush=True)
