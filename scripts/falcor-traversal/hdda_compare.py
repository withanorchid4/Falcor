"""Mogwai entrypoint: same-frame randomized HDDA-only comparison, no JFA/ROMA.
Configuration: HDDA_COMPARE_CONFIG. Fresh process per scene/grid.
"""
import json
import os
import random
from pathlib import Path
from falcor import RenderGraph, createPass, float3

ROOT = Path(__file__).resolve().parents[2]
config = json.loads(Path(os.environ['HDDA_COMPARE_CONFIG']).read_text(encoding='utf-8'))
out = Path(config['output'])
out.mkdir(parents=True, exist_ok=True)
scene, cell = config['scene'], config['cell']
width, height = config.get('resolution', [1920, 1080])
warmup, frames = config.get('warmup', 20), config.get('frames', 100)
algorithms = config.get('algorithms', ['dda', 'dda-absolute', 'hdda', 'hdda-packed', 'fast-hdda', 'fast-hdda-vvgi'])
m.resizeFrameBuffer(width, height)
m.clock.pause()
m.loadScene(str(ROOT / 'scripts/scenes' / ('Sponza.pyscene' if scene == 'sponza' else 'EmeraldSquare.pyscene')))
camera = json.loads((ROOT / 'build/roma-comparison' / scene / 'cell-0.2/comparison.json').read_text())['camera']
cam = m.scene.camera
cam.position = float3(*camera['position'])
cam.target = float3(*camera['target'])
cam.up = float3(*camera['up'])
cam.focalLength = camera['focalLength']
cam.frameHeight = camera['frameHeight']
graph = RenderGraph('HDDAComparison')
p = createPass('RayTraversalExperiment', {'cellSize': cell, 'synchronousTiming': True})
graph.addPass(p, 'Experiment')
graph.markOutput('Experiment.color')
graph.markOutput('Experiment.result')
m.addGraph(graph)
m.renderFrame()
assert not p.enabled
p.enabled = True
build = {}
for algorithm in algorithms:
    p.algorithm = algorithm
    for attempt in range(16):
        m.renderFrame()
        stats = p.getStats()
        if stats['status'] == 'Ready':
            break
    else:
        raise RuntimeError(str(stats))
    build[algorithm] = stats
samples = {name: [] for name in algorithms}
rng = random.Random(20261127)
for iteration in range(warmup + frames):
    order = algorithms.copy()
    rng.shuffle(order)
    for name in order:
        p.algorithm = name
        m.renderFrame()
        stats = p.getStats()
        assert stats['status'] == 'Ready', stats
        assert stats['buildCount'] == build[algorithms[-1]]['buildCount'], 'Unexpected rebuild during timing'
        if iteration >= warmup:
            samples[name].append({k: stats[k] for k in ('traceMs', 'visualizeMs', 'steadyPassMs')})
for name in algorithms:
    p.algorithm = name
    m.renderFrame()
    p.saveResults(str(out / (name + '.bin')))
result = dict(scene=scene, cell=cell, resolution=[width, height], camera=camera,
              warmup=warmup, frames=frames, seed=20261127, algorithms=algorithms,
              samples=samples, build=build, grid=p.getStats())
(out / 'timings.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print('HDDA_COMPARE_PASS', scene, cell, flush=True)
p.enabled = False
m.renderFrame()
exit()
