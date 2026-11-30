"""1920x1080 matched half-FG comparison. Run inside Mogwai after port acceptance."""
from falcor import *
from pathlib import Path
import os,json,runpy,time,traceback,hashlib
R=Path(__file__).resolve().parents[2];O=Path(os.environ['UE_WC_BENCH_OUTPUT']);O.mkdir(parents=True,exist_ok=False)
WARM=int(os.environ.get('UE_WC_WARMUP','8192'));N=int(os.environ.get('UE_WC_FRAMES','32768'));PN=int(os.environ.get('UE_WC_PT_FRAMES','8192'))
info={'resolution':[1920,1080],'fg_resolution':[960,540],'warmup':WARM,'accumulation':N,'pt_spp_per_frame':8,'pt_frames_per_sequence':PN,'runs':{},'started':time.time(),'ue_reference':'f914da43d1d0536efac934ed3e68f808d48475ff'}
def frames(n):
    for _ in range(n):renderFrame()
def save(stage):info['stage']=stage;(O/'progress.json').write_text(json.dumps(info,indent=2))
def capture(tag):m.frameCapture.baseFilename=tag;m.frameCapture.capture()
def activate(g):
    g.updatePass('Accumulate',{'enabled':True,'autoReset':False,'precisionMode':'SingleCompensated'})
    g.updatePass('Display',{'autoExposure':False,'useSceneMetadata':False,'operator':'Aces','filmSpeed':100.,'fNumber':1.,'shutter':1.})
    g.markOutput('Accumulate.output');m.addGraph(g);m.setActiveGraph(g)
    m.loadScene(str(R/'scripts/scenes/SponzaLambert.pyscene'));m.clock.pause();m.scene.camera.animated=False
    m.scene.getLight('Atrium Point').active=True;m.scene.getLight('Atrium Sun').active=False
    m.frameCapture.outputDir=str(O);m.frameCapture.captureAllOutputs=False
    frames(1)
def timing(name):
    m.profiler.enabled=True;frames(32);runs=[]
    for _ in range(3):m.profiler.start_capture();frames(256);runs.append(m.profiler.end_capture())
    m.profiler.enabled=False;(O/(name+'-timing.json')).write_text(json.dumps(runs))
try:
    factory=runpy.run_path(str(R/'scripts/DDGIAccumulated.py'))['render_graph_DDGIAccumulated']
    for name,wc in [('worldcache',True),('ddgi',False)]:
        save(name+' setup');g=factory('half',world_cache=wc);p=g.getPass('WorldCache' if wc else 'DDGI')
        common={'autoBounds':True,'gridCounts':uint3(24,12,16),'raysPerProbe':256,'hysteresis':.97,'normalBias':.05,'viewBias':.05,'useWRC':False,'useRTXDI':False,'restirGather':False,'jitterHalfGather':False,'gatherSpecular':False,'halfResolutionGather':True,'finalGather':True}
        p.set_properties(common);activate(g)
        acc=g.getPass('Accumulate');acc.enabled=False;save(name+' warmup');frames(WARM);acc.enabled=True;acc.reset()
        points=sorted(set([1,16,64,256,1024,4096,N//2,N]));points=[i for i in points if i<=N]
        for i in range(1,N+1):
            renderFrame()
            if i in points:capture(name+'-'+str(i));save(name+' '+str(i))
        info['runs'][name]={'properties':dict(p.properties),'stats':dict(p.stats),'checkpoints':points}
        assert info['runs'][name]['stats']['finite']
        timing(name);m.removeGraph(g)
    g=runpy.run_path(str(R/'scripts/PTReference.py'))['PTReference'];activate(g)
    g.markOutput('Visibility.normW');frames(1);capture('mask');g.unmarkOutput('Visibility.normW')
    pt=g.getPass('PT');pt.useFixedSeed=True;acc=g.getPass('Accumulate')
    for label,offset in [('a',1),('b',100001)]:
        acc.reset()
        for i in range(PN):
            pt.fixedSeed=offset+i;renderFrame()
            if i+1 in [PN//2,PN]:capture('pt-'+label+'-'+str((i+1)*8))
            if (i+1)%512==0:save('PT '+label+' '+str(i+1))
    info['elapsed']=time.time()-info['started'];(O/'complete.json').write_text(json.dumps(info,indent=2))
except Exception:(O/'failure.txt').write_text(traceback.format_exc())
finally:exit()
