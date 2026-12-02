"""AMD GI-1.2 first-use shader/runtime smoke; reduced explicit cache capacity, no PT."""
from falcor import *
from pathlib import Path
import os,sys,runpy,json,traceback,time
R=Path(__file__).resolve().parents[2];O=Path(os.environ['AMD_GI12_SMOKE_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
try:
 sys.path.insert(0,str(R/'scripts'))
 factory=runpy.run_path(str(R/'scripts/DDGIAccumulated.py'))['render_graph_DDGIAccumulated']
 g=factory('half',world_cache=True)
 g.getPass('WorldCache').set_properties({'amdGI12':True,'amdGI12NativeGather':False,'amdGI12Diagnostics':True,'sharc':False,'kajiya':False,'amdGI12BucketBits':10,'amdGI12TilesPerBucketBits':3,'commonCacheGather':True,'gatherDiffuse':True,'gatherSpecular':False,'restirGather':False,'useRTXDI':False,'useWRC':False,'jitterHalfGather':False})
 g.updatePass('Accumulate',{'enabled':True,'autoReset':False,'precisionMode':'SingleCompensated'})
 g.markOutput('Accumulate.output');m.addGraph(g);m.setActiveGraph(g)
 m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));m.clock.pause();m.scene.animated=False
 m.scene.getLight('Atrium Point').active=False;m.scene.getLight('Atrium Sun').active=True;m.scene.getLight('Atrium Sun').intensity=float3(50.)
 m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
 records=[]
 frames=int(os.environ.get('AMD_GI12_SMOKE_FRAMES','64'))
 assert frames>=16
 for i in range(1,frames+1):
  renderFrame()
  if i in [1,2,4,8,16,32,64] or i==frames:
   stats=dict(g.getPass('WorldCache').stats)
   assert stats['amdGI12'] is True,stats
   assert stats['amdGI12Updates']==i,stats
   assert stats['amdGI12AllocatedBytes']>0 and stats['amdGI12MaxRays']>0,stats
   records.append({'frame':i,'stats':stats});(O/'progress.json').write_text(json.dumps(records,indent=2))
 final=records[-1]['stats']
 assert final['amdGI12DiagnosticsEnabled'] is True,final
 assert final['amdGI12LiveTiles']>0 and final['amdGI12PrimaryVisibility']>0,final
 assert final['amdGI12SampledDirectValid']>0,final
 assert final['amdGI12CacheHits']>0,final
 assert final['amdGI12SampledNonfinite']==0,final
 assert final['amdGI12QueryEligible']==final['amdGI12CacheHits']+final['amdGI12LocalFallback'],final
 assert final['amdGI12AllocatedBytes']==final['amdGI12AllocatedBufferBytes']+final['amdGI12AllocatedTextureBytes'],final
 m.frameCapture.baseFilename='amdgi12-'+str(frames);m.frameCapture.capture()
 (O/'complete.json').write_text(json.dumps(records,indent=2))
except BaseException:
 (O/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
