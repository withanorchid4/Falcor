"""Mogwai WC-only dense read-only convergence experiment (no PT).

WC_DENSE_OUTPUT must be a new absolute directory. Defaults: WARMUP=4096,
SETTLE=4096, FRAMES=128, SAMPLES=64, W=320, H=180 (WC_DENSE_ prefix).
8/8/4 is a diagnostic smoke budget. Evaluation never calls renderFrame().
RGB is cached-only dense FG: sum cache-hit contributions, zero for misses,
divided by all N directions. Alpha marks primary surfaces. Optional sibling
<tag>-coverage.exr R records cacheHitCount/N independently of that mask.
Run scoring separately with score_wc_dense_convergence.py on the host.
"""
from pathlib import Path
import hashlib
import json
import os
import runpy
import subprocess
import time
import traceback
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]


def configuration():
    defaults = {'WARMUP': 4096, 'SETTLE': 4096, 'FRAMES': 128,
                'SAMPLES': 64, 'W': 320, 'H': 180}
    values = {key.lower(): int(os.environ.get('WC_DENSE_' + key, value))
              for key, value in defaults.items()}
    if any(value < 1 for value in values.values()):
        raise ValueError('All WC_DENSE numerical settings must be positive')
    values.update(scene=str(ROOT / 'scripts/scenes/SponzaLambert.pyscene'),
                  sun_override=None, resolution=[1920, 1080],
                  diagnostic=any(values[k.lower()] != v for k, v in defaults.items()),
                  old_sun=200, new_sun=25, late_frames=64, new_pt_seconds=0,
                  directions='fixed cosine Hammersley; sequence 0, alternate sequence 1',
                  rgb_semantics='cached-only FG: cache-hit contributions summed; miss zero; divide by all N directions',
                  alpha_semantics='primary surface hit 1; background 0; independent of cache coverage',
                  coverage_semantics='optional sibling -coverage.exr R = cacheHitCount/N',
                  timing='offline query wall cost, including device synchronization; not GI cost')
    return values


def run(renderer, render_frame, quit_app):
    output = None
    output_created = False
    info = {'status': 'initializing', 'started': time.time(), 'evaluations': [],
            'training': [], 'normal_training_frames': 0}
    try:
        output = Path(os.environ['WC_DENSE_OUTPUT'])
        if not output.is_absolute():
            raise ValueError('WC_DENSE_OUTPUT must be absolute')
        output.mkdir(parents=True, exist_ok=False)
        output_created = True
        h = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name('four_gi_scene_benchmark.py'))))
        config = configuration()
        info['config'] = config
        manifest = h.snapshot_inputs(output, config)
        for source in (Path(__file__), Path(__file__).with_name('score_wc_dense_convergence.py'),
                       Path(__file__).with_name('magma_palette.json')):
            data = source.read_bytes()
            target = output / 'inputs/tests/ddgi' / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            manifest.append({'source': str(source.resolve()), 'snapshot': str(target.relative_to(output)),
                             'sha256': hashlib.sha256(data).hexdigest()})
        h.write_json(output / 'input-hashes.json', manifest)
        try:
            result = subprocess.run(['nvidia-smi', '--query-gpu=name,driver_version', '--format=csv,noheader'],
                                    capture_output=True, text=True, timeout=15, check=True)
            info['driver'] = result.stdout.strip()
        except Exception as exc:
            raise RuntimeError('Cannot record GPU/driver identity') from exc
        renderer.resizeFrameBuffer(1920, 1080)
        renderer.profiler.enabled = False
        graph = h.make_graph('worldcache', auxiliary=False, accumulating=False)
        p = graph.getPass('WorldCache')
        expected = {'worldCache': True, 'sharc': False, 'kajiya': False, 'amdGI12': False,
                    'commonScaleEnabled': False, 'worldCacheDownsample': 8, 'worldCacheHistory': 16,
                    'primaryShadingNormalCorrection': True, 'useWRC': False}
        p.set_properties(expected)
        actual = dict(p.properties)
        for key, value in expected.items():
            if actual.get(key) != value:
                raise RuntimeError(f'Unexpected WC setting {key}: {actual.get(key)!r}')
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
            texture = p.evaluateWorldCache(samples=samples, width=config['w'], height=config['h'],
                                           sequence=sequence, outputPath=str(path))
            elapsed = time.perf_counter() - start
            after = {'stats': dict(p.stats), 'properties': dict(p.properties)}
            row = {'tag': tag, 'path': path.name, 'samples': samples, 'sequence': sequence,
                   'training_frames': info['normal_training_frames'], 'query_wall_seconds': elapsed,
                   'before': before, 'after': after, 'counters_unchanged': before == after,
                   'coverage_path': tag + '-coverage.exr',
                   'coverage_saved': path.with_name(tag + '-coverage.exr').is_file()}
            info['evaluations'].append(row)
            save_progress()
            if before != after:
                raise RuntimeError('Dense evaluation changed native counters/properties: ' + tag)
            if texture is None or not path.is_file() or path.stat().st_size == 0:
                raise RuntimeError('Dense evaluation did not synchronously save texture: ' + tag)

        # Initial ordinary frame allocates native state; reset removes this training.
        render_frame()
        p.reset()
        train(config['warmup'], 'old prewarm')
        fingerprint_before = dict(p.worldCacheFingerprint)
        evaluate('old-64')
        evaluate('old-256', 256)
        evaluate('old-64-alt', sequence=1)
        fingerprint_after = dict(p.worldCacheFingerprint)
        info['fingerprint_check'] = {'before': fingerprint_before, 'after': fingerprint_after,
                                     'unchanged': fingerprint_before == fingerprint_after}
        if fingerprint_before != fingerprint_after:
            raise RuntimeError('Read-only dense evaluation mutated cache fingerprint')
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
