"""Run after Nsight attempt: build main report, then separate query smoke/formal/report."""
from pathlib import Path
import subprocess,sys,json
R=Path(__file__).resolve().parents[2];D=R/'build/three-cache-main-20261203'
def cpu(name,*args,timeout=7200):subprocess.run([sys.executable,'-I',str(R/'tests/ddgi'/name),*map(str,args)],check=True,timeout=timeout)
def main():
 if not (D/'nsight-status.json').is_file():raise ValueError('Finish Nsight attempt before query GPU runs')
 cpu('report_three_cache.py',D)
 cpu('run_cache_query_replay.py','--main-output',D,'--output',R/'build/three-cache-query-smoke-20261203','--smoke')
 cpu('run_cache_query_replay.py','--main-output',D,'--output',R/'build/three-cache-query-20261203')
 cpu('report_cache_query_replay.py',R/'build/three-cache-query-20261203')
 print('Both reports complete')
if __name__=='__main__':main()
