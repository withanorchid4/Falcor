"""Mogwai driver: one static scene, selected native GI backends, no PT.

Run Mogwai --script <this file>. Required GI_BENCH_OUTPUT is a NEW directory;
GI_BENCH_SCENE is an absolute .pyscene/asset path (run once per scene, e.g.
Sponza and plaza). GI_BENCH_METHODS defaults to worldcache,sharc,kajiya,amdgi12.
GI_BENCH_WARMUP=8192, GI_BENCH_ACCUM=16384; no automatic budget extension.
GI_BENCH_SUN optionally selects a directional light by exact scene name;
otherwise exactly one DirectionalLight must exist. Resolution is always 1920x1080.

Each method saves a post-warmup unaccumulated single frame, then accumulation
1/floor(N/2)/N, including Accumulate.output (EXR), Display.dst, normW and posW.
FrameCapture adds channel/frame suffixes. Timing excludes norm/pos exports,
uses 32 warmup + three 256-frame profiler batches, and retains accumulation.
complete.json/exit(0) means success, failure.txt/exit(1) means failure. Never
reuse an output directory. Helpers are shared by four_gi_nsight.py, not factories.
"""
from falcor import *
from pathlib import Path
import hashlib
import json
import os
import runpy
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
METHODS = ('worldcache', 'sharc', 'kajiya', 'amdgi12')
AUX_OUTPUTS = ('Visibility.normW', 'Visibility.posW')


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2), encoding='utf-8')


def new_output():
    path = Path(os.environ['GI_BENCH_OUTPUT'])
    if not path.is_absolute():
        raise ValueError('GI_BENCH_OUTPUT must be absolute and new')
    path.mkdir(parents=True, exist_ok=False)
    return path


def configuration(single=False):
    scene = Path(os.environ['GI_BENCH_SCENE'])
    if not scene.is_absolute() or not scene.is_file():
        raise ValueError('GI_BENCH_SCENE must name an existing absolute file')
    methods = ([os.environ['GI_BENCH_METHOD'].strip()] if single else
               [s.strip() for s in os.environ.get('GI_BENCH_METHODS', ','.join(METHODS)).split(',')])
    if not methods or len(set(methods)) != len(methods) or any(s not in METHODS for s in methods):
        raise ValueError('Invalid or duplicate GI method: ' + repr(methods))
    warmup = int(os.environ.get('GI_BENCH_WARMUP', '8192'))
    accum = int(os.environ.get('GI_BENCH_ACCUM', '16384'))
    if warmup < 0 or accum < 2:
        raise ValueError('Require warmup >= 0 and accumulation >= 2')
    return {'scene': str(scene.resolve()), 'methods': methods, 'warmup': warmup,
            'accumulation': accum, 'resolution': [1920, 1080], 'sun_intensity': 50,
            'sun_override': os.environ.get('GI_BENCH_SUN'), 'new_pt_seconds': 0,
            'consumer': 'WC/SHaRC32/Kajiya common half-FG; AMD native full-resolution SH',
            'resource_budgets': 'factory defaults; not memory/update-budget matched',
            'timing_warmup': 32, 'timing_batches': 3, 'timing_batch_frames': 256,
            'accumulator': {'enabled': True, 'autoReset': False, 'precisionMode': 'SingleCompensated'}}


class _NoRegistration:
    """runpy factories instantiate defaults; do not register these unused graphs."""
    def addGraph(self, graph):
        pass


def make_graph(method, auxiliary=True, accumulating=False):
    scripts = str(ROOT / 'scripts')
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    if method == 'amdgi12':
        factory = runpy.run_path(str(ROOT / 'scripts/AmdGI12.py'),
                                init_globals={'m': _NoRegistration()})['render_graph_AmdGI12']
        graph = factory(bucket_bits=14, tile_bits=4, common_fg=False)
    else:
        factory = runpy.run_path(str(ROOT / 'scripts/CacheNativeComparison.py'),
                                init_globals={'m': _NoRegistration()})['render_graph_CacheNativeComparison']
        graph = factory('wc' if method == 'worldcache' else method, compact=True)
    graph.updatePass('Visibility', {'adjustShadingNormals': True})
    props = {'primaryShadingNormalCorrection': True, 'jitterHalfGather': False,
             'kajiyaLinearSH': True, 'kajiyaDiagnostics': False, 'amdGI12Diagnostics': False,
             'useWRC': False}
    graph.getPass('WorldCache').set_properties(props)
    graph.updatePass('Accumulate', {'enabled': accumulating, 'autoReset': False,
                                    'precisionMode': 'SingleCompensated'})
    graph.markOutput('Accumulate.output')
    if auxiliary:
        for channel in AUX_OUTPUTS:
            graph.markOutput(channel)
    props = dict(graph.getPass('WorldCache').properties)
    expected = ({'amdGI12': True, 'amdGI12NativeGather': True, 'finalGather': False,
                 'halfResolutionGather': False} if method == 'amdgi12' else
                {'finalGather': True, 'halfResolutionGather': True,
                 'sharc': method == 'sharc', 'kajiya': method == 'kajiya',
                 'sharcCompact': True, 'kajiyaLinearSH': True})
    expected['primaryShadingNormalCorrection'] = True
    for key, value in expected.items():
        if props.get(key) != value:
            raise RuntimeError(f'{method}: unexpected {key}={props.get(key)!r}, expected {value!r}')
    return graph


def vec(value):
    return [value.x, value.y, value.z]


def light_records(scene):
    # Light.cpp binds no Light.type property. Use the actual bound derived class,
    # NOT a nonexistent light.type or class-name substring (Distant != Directional).
    return [{'name': light.name, 'type': type(light).__name__, 'active': light.active,
             'intensity': vec(light.intensity),
             'direction': vec(light.direction) if isinstance(light, DirectionalLight) else None}
            for light in scene.lights]


def configure_scene(renderer, config):
    renderer.clock.pause()
    renderer.scene.animated = False
    lights = list(renderer.scene.lights)
    before = light_records(renderer.scene)
    for light in lights:
        light.active = False
        light.animated = False
    suns = [light for light in lights if isinstance(light, DirectionalLight)
            and (not config['sun_override'] or light.name == config['sun_override'])]
    if len(suns) != 1:
        raise RuntimeError('Select exactly one DirectionalLight with GI_BENCH_SUN; lights=' + repr(before))
    suns[0].active = True
    suns[0].intensity = float3(50.)
    settings = renderer.scene.renderSettings
    settings.useEnvLight = False
    settings.useEmissiveLights = False
    settings.useAnalyticLights = True
    renderer.scene.renderSettings = settings  # getter returns a copy
    # Zero the loaded HDR first (record it), then detach it entirely. This also
    # removes background sampling and AMD's native environment resource path.
    environment = renderer.scene.envMap
    environment_before = environment.intensity if environment is not None else None
    if environment is not None:
        environment.intensity = 0.
    environment_after = environment.intensity if environment is not None else None
    renderer.scene.envMap = None
    return {'before': before, 'after': light_records(renderer.scene),
            'sun': suns[0].name, 'environment_map': None,
            'environment_intensity_before': environment_before,
            'environment_intensity_after': environment_after,
            'useEnvLight': renderer.scene.renderSettings.useEnvLight,
            'useEmissiveLights': renderer.scene.renderSettings.useEmissiveLights}


def state(renderer, graph):
    camera = renderer.scene.camera
    return {'camera': {'position': vec(camera.position), 'target': vec(camera.target),
                       'up': vec(camera.up), 'focalLength': camera.focalLength,
                       'frameHeight': camera.frameHeight},
            'properties': dict(graph.getPass('WorldCache').properties),
            'stats': dict(graph.getPass('WorldCache').stats),
            'scene_stats': dict(renderer.scene.stats), 'lights': light_records(renderer.scene)}


def snapshot_inputs(output, config):
    # Freeze all four implementations, reconstruct/GBuffer/accumulation/display,
    # factory scripts and scene wrappers (including indirectly runpy-loaded scenes).
    files = {Path(__file__).resolve(), Path(__file__).with_name('four_gi_nsight.py').resolve(),
             Path(config['scene'])}
    for directory in ('Source/RenderPasses/RTXGIDDGI', 'Source/RenderPasses/DDGIReconstruct',
                      'Source/RenderPasses/GBuffer', 'Source/RenderPasses/AccumulatePass',
                      'Source/RenderPasses/ToneMapper', 'scripts/scenes', 'external/sharc'):
        files.update(p for p in (ROOT / directory).rglob('*')
                     if p.is_file() and p.suffix in ('.py', '.pyscene', '.cpp', '.h', '.slang', '.slangh', '.txt'))
    files.update(ROOT / 'scripts' / name for name in
                 ('CacheNativeComparison.py', 'DDGIAccumulated.py', 'AmdGI12.py'))
    manifest = []
    for index, source in enumerate(sorted(files)):
        data = source.read_bytes()
        try:
            relative = source.relative_to(ROOT)
        except ValueError:
            relative = Path('external-scene') / (str(index) + '-' + source.name)
        target = output / 'inputs' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        manifest.append({'source': str(source), 'snapshot': str(target.relative_to(output)),
                         'sha256': hashlib.sha256(data).hexdigest()})
    write_json(output / 'input-hashes.json', manifest)
    return manifest


def verify_inputs(output, manifest):
    changes = [row['source'] for row in manifest if not Path(row['source']).is_file()
               or hashlib.sha256(Path(row['source']).read_bytes()).hexdigest() != row['sha256']]
    write_json(output / 'input-verification.json', {'changed': changes, 'checked_at': time.time()})
    if changes:
        raise RuntimeError('Inputs changed during run: ' + repr(changes))


def benchmark(renderer, render_frame, quit_app):
    output = None
    try:
        output = new_output()
        config = configuration()
        started = time.perf_counter()
        info = {'config': config, 'runs': {}, 'started': time.time()}
        manifest = snapshot_inputs(output, config)
        renderer.resizeFrameBuffer(1920, 1080)
        renderer.profiler.enabled = False

        def progress(stage):
            info['stage'] = stage
            write_json(output / 'progress.json', info)

        def frames(count):
            start = time.perf_counter()
            for _ in range(count):
                render_frame()
            return time.perf_counter() - start

        for method in config['methods']:
            progress(method + ' preparation')
            prep = time.perf_counter()
            graph = make_graph(method)
            renderer.addGraph(graph)
            renderer.setActiveGraph(graph)
            renderer.loadScene(config['scene'])
            lights = configure_scene(renderer, config)
            renderer.frameCapture.outputDir = str(output)
            renderer.frameCapture.captureAllOutputs = False
            compile_seconds = frames(2)
            p = graph.getPass('WorldCache')
            p.reset()
            run = {'lighting': lights, 'initial': state(renderer, graph),
                   'preparation_seconds': time.perf_counter() - prep,
                   'preparation_render_seconds': compile_seconds, 'captures': []}
            info['runs'][method] = run
            progress(method + ' warmup')
            run['warmup_render_seconds'] = frames(config['warmup'])

            def capture(label, count):
                base = method + '-' + label
                renderer.frameCapture.baseFilename = base
                capture_start = time.perf_counter()
                renderer.frameCapture.capture()
                run['captures'].append({'baseFilename': base, 'accumulated_frames': count,
                                        'capture_seconds': time.perf_counter() - capture_start})

            run['single_render_seconds'] = frames(1)
            capture('single', 0)
            acc = graph.getPass('Accumulate')
            acc.enabled = True
            acc.reset()
            progress(method + ' accumulation')
            checkpoints = {1, config['accumulation'] // 2, config['accumulation']}
            accumulation_render_seconds = 0.
            for frame in range(1, config['accumulation'] + 1):
                accumulation_render_seconds += frames(1)
                if frame in checkpoints:
                    capture('accum-' + str(frame), frame)
                    progress(method + ' accumulated ' + str(frame))
            run['accumulation_render_seconds'] = accumulation_render_seconds
            run['quality_end'] = state(renderer, graph)
            for channel in AUX_OUTPUTS:
                graph.unmarkOutput(channel)
            run['timing_recompile_render_seconds'] = frames(1)
            progress(method + ' timing')
            renderer.profiler.enabled = True
            run['timing_warmup_render_seconds'] = frames(32)
            batches, wall_seconds = [], []
            for _ in range(3):
                renderer.profiler.start_capture()
                wall_seconds.append(frames(256))
                batches.append(renderer.profiler.end_capture())
            renderer.profiler.enabled = False
            write_json(output / (method + '-timing.json'), batches)
            run['timing_batch_render_seconds'] = wall_seconds
            run['final'] = state(renderer, graph)
            if run['initial']['camera'] != run['final']['camera'] or run['initial']['lights'] != run['final']['lights']:
                raise RuntimeError(method + ': camera or lights changed')
            renderer.removeGraph(graph)
            verify_inputs(output, manifest)
        info['elapsed_seconds'] = time.perf_counter() - started
        progress('complete')
        write_json(output / 'complete.json', info)
    except BaseException:
        error = traceback.format_exc()
        if output is not None:
            (output / 'failure.txt').write_text(error, encoding='utf-8')
        else:
            sys.stderr.write(error)
        quit_app(1)
        raise
    else:
        quit_app(0)


# Mogwai executes in a fresh globals dict (no guaranteed __name__ == '__main__').
# runpy helper loads contain no renderer and must not start a benchmark.
if 'm' in globals() and 'renderFrame' in globals():
    benchmark(m, renderFrame, exit)
