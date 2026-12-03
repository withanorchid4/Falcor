"""Native SHaRC/Kajiya cache-component response calibration; no PT.

One ordinary training render per step, then synchronous read-only fixed-direction
queries. CACHE_DENSE_METHOD selects sharc/kajiya; BUDGET is respectively native
sharcUpdateDownsample (default 5) or kajiyaUpdateStride (default 1), not a scan.
Kajiya measures persistent incident SH * B * albedo only, without live direct.
These are each method's own cache-component responses, not equal-order full GI.
"""
from pathlib import Path
import hashlib
import os
import runpy
import subprocess
import time
import traceback
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BUDGET = {'sharc': 5, 'kajiya': 1}
BUDGET_PROPERTY = {'sharc': 'sharcUpdateDownsample', 'kajiya': 'kajiyaUpdateStride'}


def plain(value):
    """Convert native property vectors before JSON serialization/equality."""
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    if all(hasattr(value, axis) for axis in ('x', 'y', 'z')):
        axes = ('x', 'y', 'z', 'w') if hasattr(value, 'w') else ('x', 'y', 'z')
        return [plain(getattr(value, axis)) for axis in axes]
    return value


def configuration():
    method = os.environ.get('CACHE_DENSE_METHOD', 'sharc').lower()
    if method not in DEFAULT_BUDGET:
        raise ValueError('CACHE_DENSE_METHOD must be sharc or kajiya')
    # Reuse WC's exact formal defaults, diagnostics and metadata, without changing
    # process environment or importing its Mogwai autorun block.
    wc = runpy.run_path(str(Path(__file__).with_name('wc_dense_convergence.py')))
    defaults = {'warmup': 4096, 'settle': 4096, 'frames': 128,
                'samples': 64, 'w': 320, 'h': 180}
    config = wc['configuration']()
    for key, value in defaults.items():
        config[key] = int(os.environ.get('CACHE_DENSE_' + key.upper(), value))
    if any(config[key] < 1 for key in defaults):
        raise ValueError('CACHE_DENSE numerical settings must be positive')
    if config['samples'] != 64:
        raise ValueError('Calibration requires exactly 64 fixed step-query directions')
    budget = int(os.environ.get('CACHE_DENSE_BUDGET', DEFAULT_BUDGET[method]))
    if not 1 <= budget <= (32 if method == 'sharc' else 64):
        raise ValueError('Native budget outside supported range')
    config.update(method=method, budget=budget, budget_property=BUDGET_PROPERTY[method],
                  diagnostic=any(config[key] != value for key, value in defaults.items()),
                  commonScaleEnabled=False, preserveLightHistory=True,
                  component=('persistent incident SH * B * albedo; no live direct'
                             if method == 'kajiya' else 'cached total outgoing radiance'),
                  comparison_scope='own old-to-final cache-component response; not full physical GI order')
    return config


def run(renderer, render_frame, quit_app):
    output_created = False
    info = {'status': 'initializing', 'started': time.time(), 'evaluations': [],
            'training': [], 'normal_training_frames': 0}
    try:
        output = Path(os.environ['CACHE_DENSE_OUTPUT'])
        if not output.is_absolute():
            raise ValueError('CACHE_DENSE_OUTPUT must be absolute')
        output.mkdir(parents=True, exist_ok=False)
        output_created = True
        config = configuration()
        info['config'] = config
        h = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name('four_gi_scene_benchmark.py'))))
        manifest = h.snapshot_inputs(output, config)
        for name in ('cache_dense_convergence.py', 'score_cache_dense_convergence.py',
                     'run_cache_dense_calibration.py', 'wc_dense_convergence.py',
                     'score_wc_dense_convergence.py', 'magma_palette.json'):
            source = Path(__file__).with_name(name)
            data = source.read_bytes()
            target = output / 'inputs/tests/ddgi' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            manifest.append({'source': str(source.resolve()), 'snapshot': str(target.relative_to(output)),
                             'sha256': hashlib.sha256(data).hexdigest()})
        h.write_json(output / 'input-hashes.json', manifest)
        result = subprocess.run(['nvidia-smi', '--query-gpu=name,driver_version', '--format=csv,noheader'],
                                capture_output=True, text=True, timeout=15, check=True)
        info['driver'] = result.stdout.strip()
        renderer.resizeFrameBuffer(*config['resolution'])
        renderer.profiler.enabled = False
        graph = h.make_graph(config['method'], auxiliary=False, accumulating=False)
        p = graph.getPass('WorldCache')
        expected = {'worldCache': True, 'sharc': config['method'] == 'sharc',
                    'kajiya': config['method'] == 'kajiya', 'amdGI12': False,
                    'commonScaleEnabled': False, 'primaryShadingNormalCorrection': True,
                    'useWRC': False, 'preserveLightHistory': True, 'worldCacheMaxIntensity': 40.0,
                    config['budget_property']: config['budget']}
        p.set_properties(expected)
        actual = dict(p.properties)
        for key, value in expected.items():
            if actual.get(key) != value:
                raise RuntimeError(f'Unexpected native setting {key}: {actual.get(key)!r}')
        renderer.addGraph(graph)
        renderer.setActiveGraph(graph)
        renderer.loadScene(config['scene'])
        info['lighting'] = h.configure_scene(renderer, config)
        sun = renderer.scene.getLight(info['lighting']['sun'])
        sun.intensity = h.float3(float(config['old_sun']))
        info['initial_state'] = h.state(renderer, graph)

        def save_progress():
            h.write_json(output / 'progress.json', info)

        def train(count, stage):
            before = dict(p.stats)
            start = time.perf_counter()
            for _ in range(count):
                render_frame()
                info['normal_training_frames'] += 1
            info['training'].append({'stage': stage, 'frames': count,
                                     'total_training_frames': info['normal_training_frames'],
                                     'render_wall_seconds': time.perf_counter() - start,
                                     'stats_before': before, 'stats_after': dict(p.stats)})
            save_progress()

        def evaluate(tag, samples=None, sequence=0):
            samples = config['samples'] if samples is None else samples
            before = {'stats': dict(p.stats), 'properties': dict(p.properties)}
            start = time.perf_counter()
            path = output / (tag + '.exr')
            texture = p.evaluateCache(samples=samples, width=config['w'], height=config['h'],
                                      sequence=sequence, outputPath=str(path))
            after = {'stats': dict(p.stats), 'properties': dict(p.properties)}
            coverage = output / (tag + '-coverage.exr')
            info['evaluations'].append({'tag': tag, 'path': path.name, 'samples': samples,
                'sequence': sequence, 'training_frames': info['normal_training_frames'],
                'query_wall_seconds': time.perf_counter() - start, 'before': before, 'after': after,
                'counters_unchanged': before == after, 'coverage_path': coverage.name,
                'coverage_saved': coverage.is_file()})
            save_progress()
            if before != after:
                raise RuntimeError('Dense evaluation changed native counters/properties: ' + tag)
            if texture is None or not path.is_file() or path.stat().st_size == 0:
                raise RuntimeError('Dense evaluator did not synchronously save RGBA: ' + tag)
            if not coverage.is_file() or coverage.stat().st_size == 0:
                raise RuntimeError('Dense evaluator did not synchronously save coverage: ' + tag)

        render_frame()
        p.reset()
        train(config['warmup'], 'old prewarm')
        fingerprint_before = plain(dict(p.cacheFingerprint))
        evaluate('old-64')
        evaluate('old-256', 256)
        evaluate('old-64-alt', sequence=1)
        fingerprint_after = plain(dict(p.cacheFingerprint))
        info['fingerprint_check'] = {'before': fingerprint_before, 'after': fingerprint_after,
                                     'unchanged': fingerprint_before == fingerprint_after}
        if fingerprint_before != fingerprint_after:
            raise RuntimeError('Read-only dense evaluation mutated native cache fingerprint')
        sun.intensity = h.float3(float(config['new_sun']))
        for step in range(1, config['frames'] + 1):
            train(1, f'step {step}')
            evaluate(f'frame-{step:03d}-64')
            if step in (32, 64, 128):
                evaluate(f'frame-{step:03d}-256', 256)
        train(config['settle'], 'final settle')
        evaluate('final-64')
        evaluate('final-256', 256)
        evaluate('final-64-alt', sequence=1)
        train(config['late_frames'], 'late endpoint check')
        evaluate('late-64')
        evaluate('late-256', 256)
        info['final_state'] = h.state(renderer, graph)
        h.verify_inputs(output, manifest)
        info.update(status='complete', elapsed_seconds=time.time() - info['started'])
        h.write_json(output / 'complete.json', info)
    except BaseException:
        if output_created:
            (output / 'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
        quit_app(1)
        raise
    else:
        quit_app(0)


if 'm' in globals() and 'renderFrame' in globals():
    run(m, renderFrame, exit)
