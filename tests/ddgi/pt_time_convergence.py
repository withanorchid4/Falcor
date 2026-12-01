"""Time-budget PT convergence snapshots, independent from earlier seed sequences."""
from falcor import *
from pathlib import Path
import os,json,runpy,time,traceback
R=Path(__file__).resolve().parents[2];O=Path(os.environ['PT_TIME_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
info={'resolution':[1920,1080],'light':'Atrium Sun','intensity':50,'spp_per_frame':8,'seed_offset':200001,'checkpoints':[],'budget_seconds':600}
try:
 g=runpy.run_path(str(R/'scripts/PTReference.py'))['PTReference']
 g.updatePass('Accumulate',{'enabled':True,'autoReset':False,'precisionMode':'SingleCompensated'})
 g.markOutput('Accumulate.output');m.addGraph(g);m.setActiveGraph(g)
 m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));m.clock.pause();m.scene.camera.animated=False
 m.scene.getLight('Atrium Point').active=False;m.scene.getLight('Atrium Sun').active=True;m.scene.getLight('Atrium Sun').intensity=float3(50.)
 m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
 for _ in range(16):renderFrame()
 pt=g.getPass('PT');pt.useFixedSeed=True;acc=g.getPass('Accumulate');acc.reset()
 frames=0;render_seconds=0.;save_seconds=0.;start=time.perf_counter()
 for budget in [60,120,180,300,450,600]:
  while render_seconds<budget:
   pt.fixedSeed=200001+frames;t=time.perf_counter();renderFrame();render_seconds+=time.perf_counter()-t;frames+=1
  t=time.perf_counter();m.frameCapture.baseFilename='pt-time-'+str(budget);m.frameCapture.capture();save_seconds+=time.perf_counter()-t
  info['checkpoints'].append({'target_seconds':budget,'render_seconds':render_seconds,'frames':frames,'spp':frames*8,'wall_seconds':time.perf_counter()-start,'save_seconds_total':save_seconds})
  (O/'progress.json').write_text(json.dumps(info,indent=2))
 (O/'complete.json').write_text(json.dumps(info,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
