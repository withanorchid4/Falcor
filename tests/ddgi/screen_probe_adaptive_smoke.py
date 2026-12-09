"""GPU adaptive-placement regression. A unit-radiance enclosure gives .5 Lambert.

Set SCREEN_PROBE_ADAPTIVE_OUTPUT to a new output directory. No PT is needed.
"""
from pathlib import Path
import json
import os
import runpy
import traceback
from falcor import *

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ['SCREEN_PROBE_ADAPTIVE_OUTPUT'])
OUT.mkdir(parents=True, exist_ok=False)
(OUT / 'thin.pyscene').write_text('''from falcor import *
material = PBRTDiffuseMaterial('Lambert')
material.baseColor = float4(.5, .5, .5, 1)
sceneBuilder.addMeshInstance(sceneBuilder.addNode('Thin', Transform(scaling=float3(.04, 1, 8))),
    sceneBuilder.addTriangleMesh(TriangleMesh.createQuad(), material))
# A black, double-sided emitter encloses the scene. This avoids a separate
# pre-existing WorldCache environment-map device-removal issue while testing
# the same analytic incident radiance, now through actual secondary hits.
emitter = StandardMaterial('UnitEmitter')
emitter.baseColor = float4(0, 0, 0, 1)
emitter.metallic = 1.
emitter.roughness = 0.  # Delta BRDF has zero NEE value at these secondary hits.
emitter.emissiveColor = float3(1)
emitter.emissiveFactor = 1.
emitter.doubleSided = True
outward = TriangleMesh.createCube(float3(200))
inward = TriangleMesh()
for vertex in outward.vertices:
    n = vertex.normal
    inward.addVertex(vertex.position, float3(-n.x, -n.y, -n.z), vertex.texCoord)
indices = outward.indices
for i in range(0, len(indices), 3):
    inward.addTriangle(indices[i], indices[i+2], indices[i+1])
sceneBuilder.addMeshInstance(sceneBuilder.addNode('Enclosure'),
    sceneBuilder.addTriangleMesh(inward, emitter))
sun = DirectionalLight('Sun')
sun.direction = float3(0, -1, 0)
sun.intensity = float3(1)
sceneBuilder.addLight(sun)
camera = Camera()
camera.position = float3(0, 3, 0)
camera.target = float3(0, 0, 0)
camera.up = float3(0, 0, -1)
sceneBuilder.addCamera(camera)
''', encoding='utf-8')


class NoRegister:
    def addGraph(self, graph): pass


records = []
try:
    for backend in ('RTXGIDDGI', 'LumenWorldCache', 'SHaRC', 'Kajiya'):
        m.resizeFrameBuffer(321, 181)
        g = runpy.run_path(str(ROOT / 'scripts' / (backend + '.py')),
                          init_globals={'m': NoRegister()})[backend]
        name = 'DDGI' if backend == 'RTXGIDDGI' else 'WorldCache'
        for channel in ('indirect', 'diffuseReflectance'):
            g.markOutput(name + '.' + channel)
        m.addGraph(g)
        m.setActiveGraph(g)
        m.loadScene(str(OUT / 'thin.pyscene'))
        p = g.getPass(name)
        p.set_properties({'finalGatherMode': 'ScreenProbeGather'})
        for stage, fraction, dims in [('uniform', 0., (321, 181)),
                                      ('adaptive', 2., (321, 181)),
                                      ('resize', 2., (327, 183)),
                                      ('exhausted', .001, (327, 183)),
                                      ('disabled', 2., (327, 183)),
                                      ('return', 2., (327, 183))]:
            m.resizeFrameBuffer(*dims)
            p.set_properties({'screenProbeAdaptiveAllocationFraction': fraction,
                              'enableGI': stage != 'disabled'})
            renderFrame()  # Check the first frame, before accumulation can hide holes.
            tag = backend + '-' + stage
            m.frameCapture.outputDir = str(OUT)
            m.frameCapture.baseFilename = tag
            m.frameCapture.captureAllOutputs = False
            m.frameCapture.capture()
            records.append({'tag': tag, 'stage': stage, 'backend': backend, 'name': name,
                            'dimensions': dims, 'properties': dict(p.properties), 'stats': dict(p.stats),
                            'accumulatedFrameCount': g.getPass('Accumulate').accumulatedFrameCount})
        m.removeGraph(g)
    (OUT / 'complete.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
except BaseException:
    (OUT / 'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
    exit(1)
    raise
else:
    exit(0)
