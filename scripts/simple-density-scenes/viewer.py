"""Run inside Mogwai. Live density controls rebuild the actual scene, not an overlay."""
import json
import os
from pathlib import Path
from falcor import *
ROOT = Path(os.environ['SIMPLE_DENSITY_REPO'])
OUT = Path(os.environ['SIMPLE_DENSITY_OUTPUT'])
loadPlugin(str(OUT / 'plugin/SimpleDensitySceneControl.dll'))
config_path = Path(os.environ['SIMPLE_DENSITY_CONFIG'])
initial = json.loads(config_path.read_text())

def vector3_json(value):
    # Falcor float3 bindings expose x/y/z but do not promise Python iteration.
    return [float(value.x), float(value.y), float(value.z)]

def camera_json(camera):
    return {name: vector3_json(getattr(camera, name)) for name in ('position','target','up')}


def simple_density_rebuild(scale, count, motion):
    if scale not in ('sponza', 'square') or not 1 <= count <= 1024:
        raise ValueError('Invalid synthetic scene configuration')
    config_path.write_text(json.dumps(dict(scale=scale, count=count, motion=motion)), encoding='utf-8')
    entry = 'SimpleDensitySquareScale.pyscene' if scale == 'square' else 'SimpleDensitySponzaScale.pyscene'
    t.time = 0
    t.pause()
    m.loadScene(str(ROOT / 'scripts/scenes' / entry))
    m.scene.camera.aspectRatio = 16 / 9
    print('Synthetic real Scene rebuilt:', scale, count, 'objects', count * 12, 'triangles; fields need rebuild')

g = RenderGraph('Synthetic open density scene')
# SceneDebugger performs its own real inline HWRT primary query; no GBuffer
# channel-name assumptions, material lighting graph, or source-scene dependency.
g.addPass(createPass('SceneDebugger', {'mode': 'FlatShaded', 'useVBuffer': False}), 'Preview')
g.addPass(createPass('SimpleDensitySceneControl', {'count': initial['count'], 'square': initial['scale']=='square', 'motion': initial['motion']}), 'Density')
g.addEdge('Preview.output', 'Density.src')
g.markOutput('Density.dst')
m.addGraph(g)
simple_density_rebuild(**initial)
if os.environ.get('SIMPLE_DENSITY_SMOKE') == '1':
    output = Path(os.environ['SIMPLE_DENSITY_CAPTURE_DIR'])
    m.frameCapture.outputDir = str(output)
    for scale in ('sponza','square'):
        for count in (64,1024):
            simple_density_rebuild(scale,count,False)
            for _ in range(3): m.renderFrame()
            m.frameCapture.baseFilename = scale + '-' + str(count)
            m.frameCapture.capture()
    # Real native-animation replay, reusing exactly the live UI callback.
    motion_rows = []
    for scale in ('sponza','square'):
        simple_density_rebuild(scale,64,True)
        camera = m.scene.camera
        fixed_camera = camera_json(camera)
        for seconds in (0,2,8):
            t.time = seconds
            t.pause()
            for _ in range(3): m.renderFrame()
            bounds = m.scene.bounds
            # Scene.cpp toPython(SceneStats) returns a flat dict of uint64 counts.
            stats = {str(key): int(value) for key, value in dict(m.scene.stats).items()}
            json.dumps(stats)  # Fail immediately if the runtime schema ever changes.
            motion_rows.append({'scale': scale, 'time': float(t.time), 'requestedTime': seconds,
                                'stats': stats, 'camera': camera_json(camera),
                                'fixedCamera': fixed_camera,
                                'bounds': [vector3_json(bounds.min_point),vector3_json(bounds.max_point)]})
            m.frameCapture.baseFilename = scale + '-motion64-time' + str(seconds)
            m.frameCapture.capture()
    (output / 'motion-readback.json').write_text(json.dumps(motion_rows,indent=2),encoding='utf-8')
    (output / 'smoke-complete.json').write_text(json.dumps({'status': 'CAPTURE_LOOP_COMPLETED', 'cases': ['sponza-64','sponza-1024','square-64','square-1024']}), encoding='utf-8')
    exit()
