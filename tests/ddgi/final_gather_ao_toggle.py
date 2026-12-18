"""AO on/off/on GPU regression for both mature FG modes. No PT or timing claim."""
from pathlib import Path
import json,os,runpy,traceback
from falcor import *
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(os.environ['FG_AO_OUTPUT']);OUT.mkdir(parents=True,exist_ok=False)
class NoRegister:
    def addGraph(self,g):pass
records=[]
try:
    runpy.run_path(str(ROOT/'tests/ddgi/reprojection_test_scene.py'))['write_noise_scene'](OUT/'ao.pyscene')
    scene=(OUT/'ao.pyscene').read_text()+"""
blockerMaterial=PBRTDiffuseMaterial('Blocker')
blockerMaterial.baseColor=float4(.3,.3,.3,1)
sceneBuilder.addMeshInstance(sceneBuilder.addNode('Blocker',Transform(translation=float3(.25,.2,0),scaling=float3(.7,.4,.7))),
    sceneBuilder.addTriangleMesh(TriangleMesh.createCube(),blockerMaterial))
"""
    (OUT/'ao.pyscene').write_text(scene)
    factory=runpy.run_path(str(ROOT/'scripts/LumenScreenProbeGather.py'),init_globals={'m':NoRegister()})['render_graph_LumenScreenProbeGather']
    g=factory(lighting_mode='FixedDepth');g.markOutput('GI.color');g.markOutput('GI.indirect');g.markOutput('Accumulate.output')
    m.resizeFrameBuffer(160,120);m.addGraph(g);m.setActiveGraph(g);m.loadScene(str(OUT/'ao.pyscene'))
    m.clock.pause();m.scene.animated=False
    p=g.getPass('GI');p.set_properties({'gatherRayStats':True})
    assert p.properties['lumenScreenProbeAO'] and p.properties['kajiyaRTDGIAO']
    assert p.properties['kajiyaRTDGIAOMethod']=='Kajiya'
    def save(tag,frames):
        for _ in range(frames):renderFrame()
        stats=dict(p.stats);props=dict(p.properties)
        enabled=props['lumenScreenProbeAO'] if stats['lumenScreenProbeGather'] else props['kajiyaRTDGIAO']
        mask=stats['lumenScreenProbeStageMask'] if stats['lumenScreenProbeGather'] else stats['kajiyaRTDGIStageMask']
        expected=131071 if enabled else 32767 if stats['lumenScreenProbeGather'] else 123391
        assert mask==expected,(tag,mask,expected)
        # Both mature FG paths now use screen-space AO, with no AO RT rays.
        assert stats['gatherOcclusionRays']==0
        m.frameCapture.outputDir=str(OUT);m.frameCapture.baseFilename=tag;m.frameCapture.captureAllOutputs=False;m.frameCapture.capture()
        records.append({'tag':tag,'properties':props,'stats':stats})
        (OUT/'progress.json').write_text(json.dumps(records,indent=2))
    for mode,key,prefix in [('LumenScreenProbeGather','lumenScreenProbeAO','lumen'),('KajiyaRTDGI','kajiyaRTDGIAO','kajiya')]:
        p.set_properties({'finalGatherMode':mode})
        save(prefix+'-on',48)
        epoch=int(p.stats['gatherMethodEpoch'])
        p.set_properties({key:False});save(prefix+'-off-first',1)
        assert int(p.stats['gatherMethodEpoch'])>epoch
        frame=p.stats['lumenScreenProbeFrame'] if prefix=='lumen' else p.stats['kajiyaRTDGIFrame']
        assert frame==1,(prefix,'history not reset',frame)
        save(prefix+'-off',48)
        p.set_properties({key:True});save(prefix+'-restore-first',1)
        frame=p.stats['lumenScreenProbeFrame'] if prefix=='lumen' else p.stats['kajiyaRTDGIFrame']
        assert frame==1,(prefix,'AO history not reset',frame)
        save(prefix+'-restore',48)
        if prefix=='kajiya':
            for method in ('Lumen','Kajiya'):
                epoch=int(p.stats['gatherMethodEpoch'])
                p.set_properties({'kajiyaRTDGIAOMethod':method})
                save('method-'+method+'-first',1)
                assert p.stats['kajiyaRTDGIFrame']==1 and p.stats['gatherMethodEpoch']>epoch
                assert p.stats['kajiyaRTDGIAOMethod']==method
                p.set_properties({'kajiyaRTDGIAOMethod':p.properties['kajiyaRTDGIAOMethod']})
                save('method-'+method,48)
                assert p.stats['kajiyaRTDGIFrame']==49
        p.set_properties({key:False})
    p.set_properties({'finalGatherMode':'LumenScreenProbeGather'});save('lumen-return-off',8)
    assert not p.properties['lumenScreenProbeAO'] and not p.properties['kajiyaRTDGIAO']
    # Round-trip preserves each independent setting.
    p.set_properties({'kajiyaRTDGIAOMethod':'Lumen'})
    p.set_properties(dict(p.properties));save('roundtrip-off',2)
    assert p.properties['kajiyaRTDGIAOMethod']=='Lumen' and not p.properties['kajiyaRTDGIAO']
    (OUT/'complete.json').write_text(json.dumps(records,indent=2))
except BaseException:
    (OUT/'failure.txt').write_text(traceback.format_exc());exit(1);raise
else:exit(0)
