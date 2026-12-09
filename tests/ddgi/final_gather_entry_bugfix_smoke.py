"""GPU regression for dedicated RTDGI entry routing and primary specular direct light."""
from pathlib import Path
import os, runpy, json, traceback
from falcor import *
R = Path(__file__).resolve().parents[2]
out = Path(os.environ['FG_BUGFIX_OUTPUT'])
out.mkdir(parents=True, exist_ok=False)
class NoRegister:
    def addGraph(self, graph): pass
records = []
try:
    m.resizeFrameBuffer(160, 120)
    for entry, name in [('DDGIKajiyaRTDGI', 'DDGI'), ('KajiyaCacheRTDGI', 'WorldCache')]:
        for enabled in (True, False):
            g = runpy.run_path(str(R / 'scripts' / (entry + '.py')), init_globals={'m': NoRegister()})[entry]
            settings = dict(g.getPass('Accumulate').properties)
            settings.update(enabled=enabled, autoReset=False, maxFrameCount=1)
            g.updatePass('Accumulate', settings)
            for output in (name + '.color', 'Reconstruct.color', 'Accumulate.output'):
                g.markOutput(output)
            m.addGraph(g); m.setActiveGraph(g)
            m.loadScene(str(R / 'scripts/scenes/SponzaLambert.pyscene'))
            m.scene.getLight('Atrium Sun').intensity = float3(50.)
            m.scene.getLight('Atrium Point').active = False
            p = g.getPass(name)
            for index, mode in enumerate(('KajiyaRTDGI', 'Traditional', 'ScreenProbeGather', 'KajiyaRTDGI', 'Traditional')):
                p.set_properties({'finalGatherMode': mode, 'halfResolutionGather': True})
                renderFrame()
                tag = entry + '-' + str(enabled) + '-' + str(index)
                m.frameCapture.outputDir = str(out); m.frameCapture.baseFilename = tag
                m.frameCapture.captureAllOutputs = False; m.frameCapture.capture()
                records.append({'tag': tag, 'name': name, 'mode': mode, 'enabled': enabled,
                                'count': g.getPass('Accumulate').accumulatedFrameCount})
                if mode == 'ScreenProbeGather' and enabled:
                    # Confirm the capped history remains stopped before the next mode change.
                    renderFrame()
                    assert g.getPass('Accumulate').accumulatedFrameCount == 1
            m.removeGraph(g)
    # A metal plane has zero diffuse response but nonzero specular direct light.
    scene = out / 'metal-direct.pyscene'
    scene.write_text('''from falcor import *
mat = StandardMaterial('Metal')
mat.baseColor = float4(.8, .8, .8, 1)
mat.metallic = 1.
mat.roughness = .3
sceneBuilder.addMeshInstance(sceneBuilder.addNode('Plane', Transform(scaling=float3(8, 1, 8))), sceneBuilder.addTriangleMesh(TriangleMesh.createQuad(), mat))
sun = DirectionalLight('Sun')
sun.direction = float3(0, -1, 0)
sun.intensity = float3(50)
sceneBuilder.addLight(sun)
cam = Camera()
cam.position = float3(0, 3, 0)
cam.target = float3(0, 0, 0)
cam.up = float3(0, 0, -1)
sceneBuilder.addCamera(cam)
''', encoding='utf-8')
    for backend, name in [('RTXGIDDGI', 'DDGI'), ('LumenWorldCache', 'WorldCache'), ('SHaRC', 'WorldCache'), ('Kajiya', 'WorldCache')]:
        g = runpy.run_path(str(R / 'scripts' / (backend + '.py')), init_globals={'m': NoRegister()})[backend]
        g.markOutput(name + '.color'); m.addGraph(g); m.setActiveGraph(g); m.loadScene(str(scene))
        p = g.getPass(name)
        for mode in ('Traditional', 'ScreenProbeGather'):
            p.set_properties({'finalGatherMode': mode, 'finalGather': True, 'enableGI': False})
            renderFrame()
            tag = 'metal-' + backend + '-' + mode
            m.frameCapture.outputDir = str(out); m.frameCapture.baseFilename = tag
            m.frameCapture.captureAllOutputs = False; m.frameCapture.capture()
        m.removeGraph(g)
    (out / 'complete.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
except BaseException:
    (out / 'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
    exit(1)
    raise
else:
    exit(0)
