"""Mogwai workload-only capture. No diagnostic dispatch time is a performance result."""
import os,json,hashlib,struct,time
from pathlib import Path
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2]
scene=os.environ.get('WORKLOAD_SCENE','sponza');mode=os.environ.get('WORKLOAD_MODE','amd-brixelizer-native')
width,height=map(int,os.environ.get('WORKLOAD_RESOLUTION','160,90').split(','))
out=Path(os.environ['WORKLOAD_OUTPUT']);out.mkdir(parents=True,exist_ok=False)
meta={'scene':scene,'mode':mode,'cell':.2,'resolution':[width,height],'load':'primary pinhole, one ray/pixel; NOT diffuse GI','performanceClaim':False}
def record(): (out/'metadata.json').write_text(json.dumps(meta,indent=2))
record();m.resizeFrameBuffer(width,height);m.clock.pause()
m.loadScene(str(ROOT/'scripts/scenes'/('SponzaLambert.pyscene' if scene=='sponza' else 'EmeraldSquareLambert.pyscene')))
camdata=json.loads((ROOT/f'build/roma-comparison/{scene}/cell-0.2/comparison.json').read_text())['camera']
cam=m.scene.camera
cam.position=float3(*camdata['position']);cam.target=float3(*camdata['target']);cam.up=float3(*camdata['up']);cam.focalLength=camdata['focalLength'];cam.frameHeight=camdata['frameHeight']
meta['camera']=camdata;record()
g=RenderGraph('Workload');p=createPass('RayTraversalExperiment',{'enabled':True,'algorithm':mode,'cellSize':.2,'synchronousTiming':True})
g.addPass(p,'Experiment');g.markOutput('Experiment.result');m.addGraph(g)
def frame():
    m.renderFrame();s=p.getStats();assert p.enabled and s['status']=='Ready',s;return s
def dump(name):
    p.saveResults(str(out/(name+'.bin')));return (out/(name+'.bin')).read_bytes()
try:
    if mode=='amd-brixelizer-native':
        history=[];previous=None;equal=0;previous_key=None;key_equal=0
        limit=640 if scene!='sponza' else 240
        for i in range(limit):
            s=frame();key=(s['native']['nativeFreeBricks'],s['native']['nativeBricksAllocated'])
            key_equal=key_equal+1 if key==previous_key else 1;previous_key=key
            if (i+1)%16==0:
                digest=hashlib.sha256(dump('live-check')).hexdigest();equal=equal+1 if digest==previous else 1;previous=digest
                history.append({'frame':i+1,'key':key,'equalOutputChecks':equal,'equalStatFrames':key_equal,'sha256':digest})
                meta['stability']=history;record();print('STABILITY',history[-1],flush=True)
            if i+1>=160 and equal>=5 and key_equal>=64:
                final_live=dump('freeze-gate')
                final_hash=hashlib.sha256(final_live).hexdigest()
                if final_hash!=previous:
                    equal=0;previous=None;continue
                meta['freezeGate']={'triggerFrame':i+1,'key':key,'equalOutputChecks':equal,'equalStatFrames':key_equal,'lastIntervalSha256':previous,'preFreezeSha256':final_hash}
                record();break
        else:raise RuntimeError('Native live stability not reached; no frozen diagnostic accepted')
        p.nativeFreeze=True
        frame();frozen_primary=dump('frozen-primary')
        assert hashlib.sha256(frozen_primary).hexdigest()==meta['freezeGate']['preFreezeSha256'],'frozen primary differs from stability gate'
        meta['freezeGate']['frozenPrimarySha256']=hashlib.sha256(frozen_primary).hexdigest();record()
    else: frame()
    if os.environ.get('WORKLOAD_DIFFUSE','0')=='1':
        p.workloadDiffuse=True
        meta['load']='diffuse secondary query workload: one cosine hemisphere ray per opaque HWRT primary triangle hit, shading normal oriented to camera, 0.01 world offset, deterministic seed1201; no radiance/GI shading'
    frame();official=dump('official');meta['frozen']=mode=='amd-brixelizer-native';meta['stats']=p.getStats();record()
    for i in range(3):frame();assert dump('repeat')==official,'official changed'
    p.workloadDiagnostic=True;frame();diagnostic=dump('diagnostic');p.saveWorkload(str(out/'workload.u32'))
    meta['exactDiagnosticOfficial']=diagnostic==official
    assert diagnostic==official,'diagnostic changed float4 output'
    frame();assert dump('diagnostic-repeat')==official,'diagnostic unstable'
    p.saveWorkload(str(out/'workload-repeat.u32'))
    meta['stableCounters']=(out/'workload.u32').read_bytes()==(out/'workload-repeat.u32').read_bytes()
    assert meta['stableCounters'],'diagnostic counters changed'
    p.workloadDiagnostic=False;frame();assert dump('official-after')==official,'official after differs'
    meta['sha256']=hashlib.sha256(official).hexdigest()
    if os.environ.get('WORKLOAD_BOTH','0')=='1':
        # Reuse exactly this field: QA -> full primary -> full secondary; no rebuild.
        m.resizeFrameBuffer(1920,1080)
        captures={}
        for load in ('primary','diffuse'):
            p.workloadDiffuse=load=='diffuse';p.workloadDiagnostic=False;frame();reference=dump(load+'-official')
            p.workloadDiagnostic=True;frame();observed=dump(load+'-diagnostic');assert observed==reference,load+' mismatch'
            p.saveWorkload(str(out/(load+'-workload.u32')))
            frame();assert dump(load+'-repeat')==reference
            p.saveWorkload(str(out/(load+'-workload-repeat.u32')))
            assert (out/(load+'-workload.u32')).read_bytes()==(out/(load+'-workload-repeat.u32')).read_bytes()
            p.workloadDiagnostic=False;frame();assert dump(load+'-after')==reference
            captures[load]={'resolution':[1920,1080],'exact':True,'stableCounters':True,'sha256':hashlib.sha256(reference).hexdigest()}
        meta['additionalCaptures']=captures
    meta['complete']=True;record()
    print('WORKLOAD_CAPTURE_COMPLETE',out,flush=True)
except Exception as e:
    meta['error']=str(e);record();raise
p.enabled=False;m.renderFrame();exit()
