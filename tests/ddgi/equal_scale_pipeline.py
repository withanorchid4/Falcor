"""Serial continuation after calibration0 Emerald completes; no new PT."""
from pathlib import Path
import subprocess,sys,json,os
R=Path(__file__).resolve().parents[2];D=R/'build/equal-scale-gi-20261202'
def cpu(script,*args):subprocess.run([sys.executable,'-I',str(R/'tests/ddgi'/script),*map(str,args)],check=True,timeout=7200)
if __name__=='__main__':
 cpu('equal_scale_block_response_score.py',D/'calibration0/emerald','--block',64)
 cpu('equal_scale_calibration_host.py',R/'tests/ddgi/equal_scale_calibration1.json')
 for s in ('sponza','emerald'):cpu('equal_scale_block_response_score.py',D/'calibration1'/s,'--block',64)
