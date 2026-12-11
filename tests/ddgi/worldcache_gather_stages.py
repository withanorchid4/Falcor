"""Read-only internal-stage energy capture. Never creates a PT graph."""
from pathlib import Path
import os,sys,json,runpy,traceback
if os.environ.get('FG_PT_PYTHON_PATH'):sys.path.insert(0,os.environ['FG_PT_PYTHON_PATH'])
import numpy as np
from falcor import *
ROOT=Path(__file__).resolve().parents[2];REF=ROOT/'build/worldcache-fg-pt-brightness-01'
OUT=Path(os.environ['FG_PT_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
Y=np.array([.2126,.7152,.0722]);records=[]
class NoRegister:
    def addGraph(self,g):pass
try:
    m.resizeFrameBuffer(640,360);m.profiler.enabled=False
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    configure=runpy.run_path(str(ROOT/'tests/ddgi/four_gi_scene_benchmark.py'),run_name='helper')['configure_scene']
    views=json.loads((REF/'complete.json').read_text())['views']
    selectedViews=os.environ.get('FG_STAGE_VIEWS','').split(',')
    if selectedViews!=['']:views=[v for v in views if v['name'] in selectedViews]
    selectedModes=os.environ.get('FG_STAGE_MODES','KajiyaRTDGI,LumenScreenProbeGather').split(',')
    for view in reversed(views):
        mask=np.load(REF/('comparison-'+view['name']+'.npz'))['mask']
        for mode in selectedModes:
            g=factory(backend='wc',comparison_mode=mode);g.updatePass('Visibility',{'adjustShadingNormals':True})
            p=g.getPass('GI');p.set_properties({'kajiyaRTDGIAO':False,'lumenScreenProbeAO':False})
            if os.environ.get('FG_STAGE_PROPERTIES'):p.set_properties(json.loads(os.environ['FG_STAGE_PROPERTIES']))
            for ch in ('GI.indirect','GI.diffuseReflectance'):g.markOutput(ch)
            m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene'))
            configure(m,{'sun_override':'Atrium Sun'});c=m.scene.camera
            c.position=float3(*view['position']);c.target=float3(*view['target']);c.up=float3(0,1,0)
            c.focalLength=view['focal'];c.frameHeight=24.;c.animated=False
            for _ in range(4096):renderFrame()
            names=('krtResolved','krtTemporalFiltered','krtSpatialFiltered') if mode=='KajiyaRTDGI' else ('lspResolved','lspTemporalFiltered')
            sums={};frames=[];clampMetrics=[]
            for sampleIndex in range(int(os.environ.get('FG_STAGE_SAMPLES','128'))):
                renderFrame();values={n:np.asarray(p.get_gather_diagnostic_texture(n).to_numpy())[...,:3].astype(np.float64) for n in names}
                values['indirect']=np.asarray(g.get_output('GI.indirect').to_numpy())[...,:3].astype(np.float64)
                if mode=='KajiyaRTDGI':
                    packed=np.asarray(p.get_gather_diagnostic_texture('krtPackedNormal').to_numpy()).copy()[...,0].view(np.uint32)
                    albedo=np.stack([(packed>>shift)&255 for shift in (0,8,16)],axis=-1).astype(float)/255.;albedo*=albedo
                else:
                    albedo=np.asarray(g.get_output('GI.diffuseReflectance').to_numpy())[...,:3].astype(np.float64)
                    traces=np.asarray(p.get_gather_diagnostic_buffer('lspTraces').to_numpy()).view(np.float32).reshape(-1,64,4)
                    info=np.asarray(p.get_gather_diagnostic_buffer('lspRayInfo').to_numpy()).view(np.uint32).reshape(-1,64)
                    probes=np.asarray(p.get_gather_diagnostic_buffer('lspProbes').to_numpy()).view(np.uint32).reshape(-1,12)
                    valid=probes[:,7]!=0
                    weighted=traces[valid,:,:3]*(64./(16>>((info[valid]>>12)&15))**2)[...,None]
                    peak=np.max(weighted,axis=-1);clamped=weighted*np.minimum(1.,10./np.maximum(peak,1e-20))[...,None]
                    clampMetrics.append({'fractionClamped':float(np.mean(peak>10)),
                        'weightedRadianceMean':float(np.mean(weighted@Y)),'clampedRadianceMean':float(np.mean(clamped@Y))})
                row={}
                for name,value in values.items():
                    weighted=value if name=='indirect' else value*albedo
                    row[name]=float((weighted@Y)[mask].mean())
                    sums[name]=sums.get(name,0)+weighted
                if mode=='KajiyaRTDGI':
                    candidate=np.asarray(p.get_gather_diagnostic_texture('krtCandidateRadiance').to_numpy())[...,:3].astype(np.float64)
                    pdf=np.asarray(p.get_gather_diagnostic_texture('krtCandidateHit').to_numpy())[...,3].astype(np.float64)
                    phase=((1,1),(1,0),(0,0),(0,1))[(4096+sampleIndex)&3]
                    halfMask=mask[phase[1]::2,phase[0]::2]
                    sampleValue=np.divide(candidate*albedo[phase[1]::2,phase[0]::2],abs(pdf[...,None])*np.pi,
                        out=np.zeros_like(candidate),where=(abs(pdf[...,None])>0)&np.isfinite(pdf[...,None]))
                    if np.any(pdf[halfMask]>0):row['candidateFullTraceMean']=float((sampleValue@Y)[halfMask].mean())
                frames.append(row)
            tag=view['name']+'-'+mode
            np.savez_compressed(OUT/(tag+'.npz'),**{k:v/len(frames) for k,v in sums.items()})
            r={'view':view['name'],'mode':mode,'AO':False,'warmupFrames':4096,'sampleFrames':len(frames),
               'means':{k:float(np.mean([f[k] for f in frames if k in f])) for k in set().union(*(f.keys() for f in frames))},'frameMeans':frames,
               'clampMetrics':clampMetrics,'properties':dict(p.properties),'stats':dict(p.stats)}
            records.append(r);(OUT/'progress.json').write_text(json.dumps(records,indent=2));m.removeGraph(g)
    (OUT/'complete.json').write_text(json.dumps(records,indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
