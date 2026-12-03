"""Short, explicitly instrumented scale/workload capture; never use for timing."""
from pathlib import Path
import runpy,os,json,traceback
R=Path(__file__).resolve().parents[2]
h=runpy.run_path(str(R/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='eq_diag_helpers')
out=Path(os.environ['EQ_DIAG_OUTPUT']);out.mkdir(parents=True,exist_ok=False)
records={}
try:
 config={'scene':os.environ['GI_BENCH_SCENE'],'sun_override':os.environ['GI_BENCH_SUN']}
 budgets=json.loads(os.environ.get('EQ_STATIC_PROPERTIES','{}'))
 for method in ('worldcache','sharc','kajiya','amdgi12'):
  g=h['make_graph'](method,auxiliary=True,accumulating=False);p=g.getPass('WorldCache')
  props={'commonScaleEnabled':True,'commonMinCell':.128,'commonFirstRadius':1.792,'commonScaleDiagnostics':True,'kajiyaDiagnostics':True,'amdGI12Diagnostics':True};props.update(budgets.get(method,{}));p.set_properties(props)
  m.addGraph(g);m.setActiveGraph(g);m.loadScene(config['scene']);lighting=h['configure_scene'](m,config)
  renderFrame();renderFrame();p.reset()
  for _ in range(4096):renderFrame()
  samples=[]
  for _ in range(8):renderFrame();samples.append(dict(p.stats))
  records[method]={'properties':dict(p.properties),'lighting':lighting,'samples':samples,'initial':h['state'](m,g)}
  m.frameCapture.outputDir=str(out);m.frameCapture.captureAllOutputs=False;m.frameCapture.baseFilename=method+'-diagnostic';m.frameCapture.capture()
  m.removeGraph(g)
 (out/'complete.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
except BaseException:
 (out/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8');exit(1);raise
else:exit(0)
