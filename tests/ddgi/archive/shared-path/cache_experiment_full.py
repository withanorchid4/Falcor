"""Full static/response screen protocol. Independent backend runs; no surface PT."""
from falcor import *
from pathlib import Path
import os,json,runpy,time,traceback
R=Path(__file__).resolve().parents[2];O=Path(os.environ['CACHE_FULL_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
SCENE=os.environ.get('CACHE_FULL_SCENE','SponzaLambert');WARM=4096;N=16384;PN=8192
CHECK=[1,2,4,8,16,32,64,128,256,512,1024,4096,8192,N];RESPONSE=[1,2,4,8,16,32,64,128,256]
info={'scene':SCENE,'resolution':[1920,1080],'fg_resolution':[960,540],'warmup':WARM,'accumulation':N,'pt_frames_per_sequence':PN,'pt_total_spp':PN*16,'checkpoints':CHECK,'response_checkpoints':RESPONSE,'temporal_frames':100,'runs':{},'started':time.time(),'notes':['timing includes developmental diagnostics/broad resource bindings','SHaRC compact, equal slots not equal bytes','cold instantaneous and cold accumulated evaluated separately','lighting response keeps histories; screen accumulation disabled','Sponza: directional Atrium Sun intensity 50, point disabled; response 50 to 12.5','Both FG backends use direct plus emission fallback without continuation; SHaRC eligibility retained']}
def frames(n):
 for _ in range(n):renderFrame()
def progress(stage):info['stage']=stage;(O/'progress.json').write_text(json.dumps(info,indent=2))
def capture(tag):m.frameCapture.baseFilename=tag;m.frameCapture.capture()
def scene_setup():
 m.loadScene(str(R/'scripts/scenes'/f'{SCENE}.pyscene'));m.clock.pause();m.scene.camera.animated=False
 if SCENE=='SponzaLambert':m.scene.getLight('Atrium Point').active=False;m.scene.getLight('Atrium Sun').active=True;m.scene.getLight('Atrium Sun').intensity=float3(50.)
 m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
 cfg=m.scene.camera
 return {'position':[cfg.position.x,cfg.position.y,cfg.position.z],'target':[cfg.target.x,cfg.target.y,cfg.target.z],'focalLength':cfg.focalLength,'frameHeight':cfg.frameHeight}
def activate(g):
 g.updatePass('Accumulate',{'enabled':True,'autoReset':False,'precisionMode':'SingleCompensated'});g.markOutput('Accumulate.output');m.addGraph(g);m.setActiveGraph(g);camera=scene_setup();frames(1);return camera
def timing(name):
 m.profiler.enabled=True;frames(32);captures=[]
 for _ in range(3):m.profiler.start_capture();frames(256);captures.append(m.profiler.end_capture())
 m.profiler.enabled=False;(O/(name+'-timing.json')).write_text(json.dumps(captures))
def set_light(scale):
 light=m.scene.getLight('Atrium Sun') if SCENE=='SponzaLambert' else m.scene.getLight('Ceiling Point')
 light.intensity=float3(50.*scale) if SCENE=='SponzaLambert' else float3(scale)
try:
 cfg=json.loads((R/'scripts/scenes/CornellRTXGI.json').read_text());cfg['directionalLight']['enabled']=False;cfg['ceilingPointLight']['enabled']=True
 (O/'cornell.json').write_text(json.dumps(cfg));os.environ['CORNELL_RTXGI_CONFIG']=str(O/'cornell.json')
 factory=runpy.run_path(str(R/'scripts/CacheExperimentScreen.py'))['render_graph_CacheExperimentScreen']
 for name,backend in [('worldcache',1),('sharc',2)]:
  progress(name+' cold');g=factory(backend,compact=True);camera=activate(g);p=g.getPass('Experiment');acc=g.getPass('Accumulate')
  # Capture the raw reconstructed frame concurrently with the accumulated frame.
  g.markOutput('Reconstruct.color');frames(1);p.reset();acc.reset()
  for i in range(1,513):
   renderFrame()
   if i in CHECK:capture(name+'-cold-'+str(i))
  g.unmarkOutput('Reconstruct.color');acc.enabled=False;progress(name+' warmup');frames(WARM);acc.enabled=True;acc.reset()
  progress(name+' steady accumulation')
  for i in range(1,N+1):
   renderFrame()
   if i in CHECK:capture(name+'-'+str(i))
   if i%2048==0:progress(name+' steady '+str(i))
  info['runs'][name]={'properties':dict(p.properties),'stats':dict(p.stats),'camera':camera};timing(name)
  # Instantaneous static sequence: no screen averaging hides temporal variation.
  acc.enabled=False;progress(name+' temporal')
  for i in range(1,101):renderFrame();capture(name+'-temporal-'+str(i))
  # Step light intensity downward; no backend-specific reset is issued.
  progress(name+' light response');set_light(.25)
  for i in range(1,257):
   renderFrame()
   if i in RESPONSE:capture(name+'-light-'+str(i))
  set_light(1.);frames(512)
  # Deterministic camera track; quantitative error is only compared at its endpoint.
  position=m.scene.camera.position;origin=(float(position.x),float(position.y),float(position.z));progress(name+' camera response');track=[]
  for i in range(1,129):
   m.scene.camera.position=float3(origin[0]+.75*float(i)/128.,origin[1],origin[2]);renderFrame()
   if i in [1,16,32,64,128]:
    q=m.scene.camera.position;track.append({'frame':i,'position':[q.x,q.y,q.z]});capture(name+'-camera-'+str(i))
  info['runs'][name]['camera_track']=track
  info['runs'][name]['responseStats']=dict(p.stats);m.removeGraph(g)
 # Three independent reference conditions. Main reference high-spp, endpoint refs lower budget.
 for condition,count in [('base',PN),('light',1024),('camera',1024)]:
  progress('PT '+condition);g=runpy.run_path(str(R/'scripts/PTReference.py'))['PTReference'];activate(g)
  if condition=='light':set_light(.25)
  if condition=='camera':m.scene.camera.position=m.scene.camera.position+float3(.75,0,0)
  frames(1)
  g.markOutput('Visibility.normW');frames(1);capture('mask-'+condition);g.unmarkOutput('Visibility.normW');frames(1)
  pt=g.getPass('PT');pt.useFixedSeed=True;acc=g.getPass('Accumulate')
  for label,offset in [('a',1),('b',100001)]:
   acc.reset()
   for i in range(count):
    pt.fixedSeed=offset+i;renderFrame()
    if i+1 in [count//2,count]:capture('pt-'+condition+'-'+label+'-'+str((i+1)*8))
    if (i+1)%512==0:progress('PT '+condition+' '+label+' '+str(i+1))
  m.removeGraph(g)
 info['elapsed']=time.time()-info['started'];(O/'complete.json').write_text(json.dumps(info,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
