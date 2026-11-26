"""Drive local Nsight MCP GPU trace and export raw responses."""
import json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'build/falcor-traversal/ablation-native-1127'
p=subprocess.Popen(['C:/Program Files/NVIDIA Corporation/Nsight Graphics 2026.4.0/host/windows-desktop-nomad-x64/ngfx-mcp.exe','--transport','stdio','--profile','native','--log-level','error'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8')
seq=0
meta={'io.modelcontextprotocol/protocolVersion':'2026-07-28','io.modelcontextprotocol/clientCapabilities':{}}
def req(method,params):
 global seq
 seq+=1;params['_meta']=meta;p.stdin.write(json.dumps({'jsonrpc':'2.0','id':seq,'method':method,'params':params})+'\n');p.stdin.flush()
 while True:
  line=p.stdout.readline()
  if not line:raise RuntimeError('MCP closed')
  d=json.loads(line)
  if d.get('id')==seq:return d

def call(name,args):
 r=req('tools/call',{'name':name,'arguments':args});r=r.get('result',r)
 if 'structuredContent' in r:return r['structuredContent']
 for c in r.get('content',[]):
  if c.get('type')=='text':
   try:return json.loads(c['text'])
   except ValueError:pass
 return r
req('server/discover',{})
if len(sys.argv)==1:
 (OUT/'trace').mkdir(exist_ok=True)
 r=call('gpu_trace.launch_session',{'executable':str(OUT/'runtime/Mogwai.exe'),'arguments':['--debug-shaders','--script',str(ROOT/'scripts/falcor-traversal/profile_native_ablation.py')],'working_dir':str(ROOT),'output_dir':str(OUT/'trace'),'mode':'collect','terminate_after_session':True,'timeout_ms':240000,'trace_configuration':{'limit_frames':18,'trigger':{'type':'frame','frame':240},'architectures':[{'architecture':'Blackwell GB20x','real_time_shader_profiler':True}]}})
 (OUT/'nsight-launch.json').write_text(json.dumps(r,indent=2));print(json.dumps(r),flush=True)
else:
 trace=next((OUT/'trace').glob('*.ngfx-gputrace'))
 r=call('gpu_trace.open_trace',{'path':str(trace)})
 (OUT/'nsight-open.json').write_text(json.dumps(r,indent=2))
 def locate(d):
  if isinstance(d,dict):
   if 'trace_id' in d:return d['trace_id']
   for v in d.values():
    t=locate(v)
    if t:return t
 tid=locate(r);assert tid,r
 for j in json.loads(Path(sys.argv[1]).read_text()):
  args=j['args'];args['trace_id']=tid;r=call(j['tool'],args)
  (OUT/(j['out']+'.json')).write_text(json.dumps(r,indent=2));print(j['out'],str(r)[:500],flush=True)
p.terminate()
