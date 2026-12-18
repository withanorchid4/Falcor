"""Read AO visibility and near/far GI contributions. No PT or performance claim."""
from pathlib import Path
import os,runpy,json,traceback,sys
if os.environ.get('FG_PT_PYTHON_PATH'):
    sys.path.insert(0,os.environ['FG_PT_PYTHON_PATH'])
import numpy as np
from falcor import *
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['RTDGI_AO_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
class NoRegister:
    def addGraph(self,g):pass
records=[]
try:
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    writer=runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))['write_noise_scene']
    writer(OUT/'plane.pyscene')
    (OUT/'contact.pyscene').write_text((OUT/'plane.pyscene').read_text()+"\nblock=PBRTDiffuseMaterial('Block');block.baseColor=float4(.3,.3,.3,1)\nsceneBuilder.addMeshInstance(sceneBuilder.addNode('Block',Transform(translation=float3(0,.2,0),scaling=float3(.8,.4,.8))),sceneBuilder.addTriangleMesh(TriangleMesh.createCube(),block))\n")
    mode=os.environ.get('RTDGI_AO_MODE','KajiyaRTDGI')
    selected=os.environ.get('RTDGI_AO_SCENES','plane,contact,sponza').split(',')
    for scene in selected:
        m.resizeFrameBuffer(640,360)
        g=factory(comparison_mode=mode,lighting_mode='FixedDepth')
        for output in ('GI.indirect','GI.color','GI.restirDebug','Visibility.posW','Visibility.normW'):g.markOutput(output)
        m.addGraph(g);m.setActiveGraph(g)
        m.loadScene(str(ROOT/'scripts/scenes/SponzaLambert.pyscene') if scene=='sponza' else str(OUT/(scene+'.pyscene')))
        m.clock.pause();m.scene.animated=False
        p=g.getPass('GI')
        for enabled in (True,False):
            p.set_properties({('kajiyaRTDGIAO' if mode=='KajiyaRTDGI' else 'lumenScreenProbeAO'):enabled});p.reset()
            for _ in range(256):renderFrame()
            sums={}
            for frame in range(24):
                renderFrame()
                for name,channel in [('indirect','GI.indirect'),('color','GI.color'),('nearFar','GI.restirDebug')]:
                    value=np.asarray(g.get_output(channel).to_numpy()).astype(np.float64).copy()
                    sums[name]=sums.get(name,0)+value
                if enabled:
                    raw=np.asarray(p.get_gather_diagnostic_texture('krtAO' if mode=='KajiyaRTDGI' else 'lspAO').to_numpy()).copy()
                    value=raw.astype(np.float64)/(255.0 if raw.dtype==np.uint8 else 1.0)
                    if mode!='KajiyaRTDGI':value=value[...,3]
                    sums['ao']=sums.get('ao',0)+value
            for key in sums:sums[key]/=24
            sums['position']=np.asarray(g.get_output('Visibility.posW').to_numpy()).copy()
            sums['normal']=np.asarray(g.get_output('Visibility.normW').to_numpy()).copy()
            sums['depth']=(np.asarray(p.get_gather_diagnostic_texture('krtFullDepth').to_numpy()).copy()
                if mode=='KajiyaRTDGI' else sums['position'][...,3].copy())
            tag=scene+('-on' if enabled else '-off')
            np.savez_compressed(OUT/(tag+'.npz'),**sums)
            m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag;m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
            records.append({'tag':tag,'scene':scene,'mode':mode,'enabled':enabled,'stats':dict(p.stats)})
            (OUT/'progress.json').write_text(json.dumps(records,indent=2))
        m.removeGraph(g)
    (OUT/'complete.json').write_text(json.dumps(records,indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
