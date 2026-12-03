"""Mogwai equal-scale GI step-response driver; no PT or automatic budget search.

Run once per scene (e.g. Sponza and plaza), with EQ_OUTPUT (new absolute dir)
and EQ_SCENE (absolute scene file). EQ_SUN selects one directional light.
EQ_METHODS is a comma list; EQ_BUDGETS is a JSON object mapping property names
(or method names) to integer budgets. EQ_CONFIG optionally names a JSON file
with the same configuration keys as configuration() returns; explicit env wins.
Default: light 50->25, 4096 warmup, 64 old mean, nonoverlapping 4-frame means
through 256, 4096 settle, two 64-frame means, eight steady 4-frame noise windows.
EQ_WARMUP/EQ_SETTLE/EQ_RESPONSE_FRAMES permit explicitly labelled diagnostics;
EQ_DIAGNOSTICS=1 enables algorithm counters. Never extends response past 256.

indirectOnly is fixed BEFORE warmup: first three use common half-FG Reconstruct
color, AMD uses native color. No external temporal accumulation spans response
windows; native cache/probe history remains on. First-frame capture belongs to
window 1-4. Final complete-color 64-frame capture switches only indirectOnly,
without clearing history. All EXRs use FrameCapture (no NumPy inside Mogwai).
Formal timing is 3x256 profiler frames on that complete-color original graph.
Nsight single-frame captures remain a separate external measurement, not claimed
by this driver. score script is host-only and validates actual captured filenames.
"""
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
BUDGET_KEYS = dict(zip(METHODS, ('worldCacheDownsample', 'sharcUpdateDownsample',
                              'kajiyaUpdateStride', 'amdGI12UpdateStride')))
DEFAULT_BUDGETS = dict(zip(BUDGET_KEYS.values(), (8, 5, 1, 1)))
COUNTERS = ('worldCacheUpdates', 'kajiyaUpdates', 'amdGI12Updates', 'updatedFrames',
            'probeUpdatesTotal')


def configuration():
    config = {'methods': list(METHODS), 'warmup': 4096, 'settle': 4096,
              'response_frames': 256, 'window_frames': 4, 'steady_frames': 64,
              'noise_windows': 8, 'resolution': [1920, 1080], 'sun_override': None,
              'sun_old': 50, 'sun_new': 25, 'diagnostics': False,
              'budgets': dict(DEFAULT_BUDGETS), 'commonScaleEnabled': True,
              'commonMinCell': .128, 'commonFirstRadius': 1.792}
    if os.environ.get('EQ_CONFIG'):
        selected = json.loads(Path(os.environ['EQ_CONFIG']).read_text(encoding='utf-8-sig'))
        unknown = set(selected) - set(config) - {'scene', 'output'}
        if unknown:
            raise ValueError('Unknown EQ_CONFIG keys: ' + repr(sorted(unknown)))
        config.update(selected)
    for env, key in (('EQ_OUTPUT', 'output'), ('EQ_SCENE', 'scene'), ('EQ_SUN', 'sun_override')):
        if env in os.environ:
            config[key] = os.environ[env]
    if 'EQ_METHODS' in os.environ:
        value = os.environ['EQ_METHODS']
        config['methods'] = json.loads(value) if value.lstrip().startswith('[') else value.split(',')
    config['methods'] = [v.strip() for v in config['methods']]
    if not config['methods'] or len(set(config['methods'])) != len(config['methods']) or any(
            v not in METHODS for v in config['methods']):
        raise ValueError('Invalid/duplicate methods')
    for env, key in (('EQ_WARMUP', 'warmup'), ('EQ_SETTLE', 'settle'),
                     ('EQ_RESPONSE_FRAMES', 'response_frames')):
        if env in os.environ:
            config[key] = int(os.environ[env])
    if 'EQ_DIAGNOSTICS' in os.environ:
        config['diagnostics'] = bool(int(os.environ['EQ_DIAGNOSTICS']))
    budgets = dict(DEFAULT_BUDGETS)
    overrides = config['budgets']
    if 'EQ_BUDGETS' in os.environ:
        overrides = json.loads(os.environ['EQ_BUDGETS'])
    for key, value in overrides.items():
        key = BUDGET_KEYS.get(key, key)
        if key not in budgets or type(value) is not int or not 1 <= value <= (
                32 if key in ('worldCacheDownsample', 'sharcUpdateDownsample') else 64):
            raise ValueError('Invalid budget: ' + repr((key, value)))
        budgets[key] = value
    config['budgets'] = budgets
    # These define this protocol, not user-tunable optimization parameters.
    for key, expected in (('window_frames', 4), ('steady_frames', 64), ('noise_windows', 8),
                          ('sun_old', 50), ('sun_new', 25), ('resolution', [1920, 1080]),
                          ('commonScaleEnabled', True), ('commonMinCell', .128),
                          ('commonFirstRadius', 1.792)):
        if config[key] != expected:
            raise ValueError(f'{key} must be {expected!r}')
    if any(type(config[k]) is not int or config[k] < 0 for k in ('warmup', 'settle')):
        raise ValueError('warmup/settle must be nonnegative integers')
    n = config['response_frames']
    if type(n) is not int or not 4 <= n <= 256 or n % 4:
        raise ValueError('response_frames must be a multiple of 4 in [4,256]')
    for key in ('scene', 'output'):
        path = Path(config[key])
        if not path.is_absolute() or (key == 'scene' and not path.is_file()):
            raise ValueError(key + ' must be absolute (scene must exist)')
        config[key] = str(path.resolve())
    config.update({'new_pt_seconds': 0, 'seed': 1337,
                   'seed_policy': 'native deterministic reset seed 1337; normal advancing frames, no per-stage reseed',
                   'measurement': 'indirectOnly=True before warmup; native cache/probe histories retained',
                   'diagnostic_run': config['warmup'] != 4096 or config['settle'] != 4096 or n != 256,
                   'timing_batches': 3, 'timing_batch_frames': 256,
                   'nsight': 'not captured here; separate external single-frame capture required'})
    return config


def benchmark(renderer, render_frame, quit_app):
    output = None
    try:
        config = configuration()
        output = Path(config['output'])
        output.mkdir(parents=True, exist_ok=False)
        h = runpy.run_path(str(Path(__file__).with_name('four_gi_scene_benchmark.py')),
                           run_name='equal_scale_helpers')
        write = h['write_json']
        started = time.perf_counter()
        info = {'config': config, 'runs': {}, 'started': time.time()}
        manifest = h['snapshot_inputs'](output, config)
        for source in (Path(__file__).resolve(), Path(__file__).with_name('equal_scale_response_score.py').resolve()):
            data = source.read_bytes()
            target = output / 'inputs/tests/ddgi' / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            manifest.append({'source': str(source), 'snapshot': str(target.relative_to(output)),
                             'sha256': hashlib.sha256(data).hexdigest()})
        write(output / 'input-hashes.json', manifest)
        renderer.resizeFrameBuffer(*config['resolution'])
        renderer.profiler.enabled = False

        def progress(stage):
            info['stage'] = stage
            write(output / 'progress.json', info)

        def frames(count):
            start = time.perf_counter()
            for _ in range(count):
                render_frame()
            return time.perf_counter() - start

        for method in config['methods']:
            prep = time.perf_counter()
            progress(method + ' setup')
            graph = h['make_graph'](method, auxiliary=True, accumulating=False)
            p = graph.getPass('WorldCache')
            properties = dict(config['budgets'], commonScaleEnabled=True, commonMinCell=.128,
                              commonFirstRadius=1.792, indirectOnly=True,
                              kajiyaDiagnostics=config['diagnostics'], amdGI12Diagnostics=config['diagnostics'])
            p.set_properties(properties)
            # Mark ALL outputs before compilation/warmup; never mutate response graph.
            if method != 'amdgi12':
                graph.markOutput('WorldCache.unfilteredColor')
            renderer.addGraph(graph)
            renderer.setActiveGraph(graph)
            renderer.loadScene(config['scene'])
            lighting = h['configure_scene'](renderer, config)
            sun = next(light for light in renderer.scene.lights if light.name == lighting['sun'])
            renderer.frameCapture.outputDir = str(output)
            renderer.frameCapture.captureAllOutputs = False
            compile_seconds = frames(2)
            p.reset()  # Only initialization reset; never at light or measurement transitions.
            run = {'lighting': lighting, 'initial': h['state'](renderer, graph),
                   'setup_seconds': time.perf_counter() - prep, 'compile_seconds': compile_seconds,
                   'captures': [], 'checkpoints': {}, 'history_checks': [], 'started': time.time()}
            info['runs'][method] = run
            for key, expected in properties.items():
                actual = dict(p.properties).get(key)
                if isinstance(expected, float):
                    valid = actual is not None and abs(actual - expected) <= 1e-6
                else:
                    valid = actual == expected
                if not valid:
                    raise RuntimeError(f'{method}: property {key}={actual!r}, expected {expected!r}')
            acc = graph.getPass('Accumulate')

            def checkpoint(label):
                value = h['state'](renderer, graph)
                previous = list(run['checkpoints'].values())
                if previous:
                    checks = {key: [previous[-1]['stats'][key], value['stats'][key]]
                              for key in COUNTERS if key in value['stats'] and key in previous[-1]['stats']}
                    run['history_checks'].append({'at': label, 'counters': checks})
                    if any(b < a for a, b in checks.values()):
                        raise RuntimeError(method + ': native history counter decreased at ' + label)
                if value['camera'] != run['initial']['camera']:
                    raise RuntimeError(method + ': camera changed at ' + label)
                run['checkpoints'][label] = value
                return value

            def capture(label, count, start=None, end=None):
                base = method + '-' + label
                renderer.frameCapture.baseFilename = base
                begin = time.perf_counter()
                renderer.frameCapture.capture()
                run['captures'].append({'label': label, 'baseFilename': base,
                                        'accumulated_frames': count, 'response_start': start,
                                        'response_end': end, 'capture_seconds': time.perf_counter() - begin})

            def mean_capture(label, count=64):
                acc.enabled = True
                acc.reset()
                seconds = frames(count)
                capture(label, count)
                acc.enabled = False
                return seconds

            progress(method + ' warmup')
            run['warmup_seconds'] = frames(config['warmup'])
            checkpoint('warmup_end')
            run['oldmean_seconds'] = mean_capture('oldmean')
            checkpoint('before_light_step')
            # No p.reset(), graph update, seed change, or external screen history here.
            sun.intensity = h['float3'](25.)
            acc.enabled = True
            acc.reset()
            progress(method + ' response')
            response_start = time.perf_counter()
            response_render = 0.
            for end in range(4, config['response_frames'] + 1, 4):
                if end > 4:
                    acc.reset()
                if end == 4:
                    response_render += frames(1)
                    capture('first1frame', 1, 1, 1)
                    checkpoint('after_first_step_frame')
                    response_render += frames(3)
                else:
                    response_render += frames(4)
                capture(f'response-{end - 3:03d}-{end:03d}', 4, end - 3, end)
            acc.enabled = False
            run['response_seconds'] = time.perf_counter() - response_start
            run['response_render_seconds'] = response_render
            checkpoint('response_end')
            progress(method + ' settle')
            run['settle_seconds'] = frames(config['settle'])
            checkpoint('settle_end')
            run['newmean_seconds'] = mean_capture('newmean')
            run['newmean_second_seconds'] = mean_capture('newmean-second')
            run['noise_render_seconds'] = sum(mean_capture(f'noise-{index:02d}', 4)
                                              for index in range(config['noise_windows']))
            checkpoint('gi_measurement_end')
            # Original complete color for reuse-PT scoring, no cache reset/reseed.
            p.set_properties({'indirectOnly': False})
            run['steady_color_seconds'] = mean_capture('steady-color')
            checkpoint('complete_color_end')
            progress(method + ' timing')
            # Same graph/output topology as quality: no response recompile/reset.
            # Match original benchmark timing's enabled external accumulator.
            acc.enabled = True
            acc.reset()
            renderer.profiler.enabled = True
            run['timing_warmup_seconds'] = frames(32)
            batches, walls = [], []
            for _ in range(3):
                renderer.profiler.start_capture()
                walls.append(frames(256))
                batches.append(renderer.profiler.end_capture())
            renderer.profiler.enabled = False
            write(output / (method + '-timing.json'), batches)
            run['timing_batch_seconds'] = walls
            run['final'] = checkpoint('final')
            run['finished'] = time.time()
            run['total_seconds'] = time.perf_counter() - prep
            renderer.removeGraph(graph)
            h['verify_inputs'](output, manifest)
        info['elapsed_seconds'] = time.perf_counter() - started
        info['finished'] = time.time()
        progress('complete')
        write(output / 'complete.json', info)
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


if 'm' in globals() and 'renderFrame' in globals():
    benchmark(m, renderFrame, exit)
