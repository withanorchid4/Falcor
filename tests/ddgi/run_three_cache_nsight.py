"""Attempt six captures; preserve permission failure without blocking CPU reports."""
from pathlib import Path
import subprocess,sys,json
R=Path(__file__).resolve().parents[2];root=R/'build/three-cache-main-20261203'
p=subprocess.run([sys.executable,'-I',str(R/'tests/ddgi/capture_four_gi_nsight.py'),str(R/'tests/ddgi/three_cache_nsight_config.json')],timeout=7200)
if p.returncode:
 logs=list((root/'nsight').glob('*/*/capture-console.log'))
 text='\n'.join(x.read_text(encoding='utf-8',errors='replace') for x in logs)
 status={'success':False,'returncode':p.returncode,'logs':[str(x.relative_to(root)) for x in logs],'error':text[-12000:],'note':'Nsight 捕获失败。详见捕获日志；本轮缺少有效单帧数据。'}
 if 'ERR_NVGPUCTRPERM' in text or 'permission' in text.lower() or 'performance counters' in text.lower():status['note']='Nsight 因 GPU 性能计数器权限不足而无法捕获，本轮单帧数据缺失。Falcor 多帧时间保留。'
else:
 status={'success':True,'note':'六次单帧 Nsight 捕获已保存，时钟保持原设置；单帧数据与 Falcor 多帧统计分别记录。','results':'nsight/capture-results.json'}
(root/'nsight-status.json').write_text(json.dumps(status,indent=2,ensure_ascii=False),encoding='utf-8');print(json.dumps(status,ensure_ascii=True))
