"""One wall-clock-limited Emerald PT sequence; Sponza reuses its old reference.

Run in Mogwai, not standalone Python. Required: GI_PT_OUTPUT (a NEW directory),
GI_PT_SCENE (absolute EmeraldSquareLambert.pyscene). Optional: GI_PT_SUN=Day,
GI_PT_BUDGET_SECONDS=240 (0 < value <= 260), GI_PT_SEED=31001.
No GPU profiling/warmup sequences or convergence-driven extensions are run.
"""
from falcor import *
from pathlib import Path
import hashlib
import json
import math
import os
import runpy
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
PROCESS_START = time.perf_counter()
MAX_SECONDS = 300.0
SAVE_RESERVE = 20.0
SPP_PER_FRAME = 8


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def vector(value):
    return [float(value.x), float(value.y), float(value.z)]


def camera_record(camera):
    result = {key: vector(getattr(camera, key)) for key in ('position', 'target', 'up')}
    for key in ('name', 'aspectRatio', 'focalLength', 'frameHeight', 'frameWidth',
                'focalDistance', 'apertureRadius', 'shutterSpeed', 'ISOSpeed',
                'nearPlane', 'farPlane'):
        result[key] = getattr(camera, key)
    return result


def main():
    output = Path(os.environ['GI_PT_OUTPUT']).expanduser().resolve()
    scene_path = Path(os.environ['GI_PT_SCENE']).expanduser()
    if not scene_path.is_absolute() or not scene_path.is_file():
        raise ValueError('GI_PT_SCENE must be an existing absolute scene path')
    scene_path = scene_path.resolve()
    if scene_path != (ROOT / 'scripts/scenes/EmeraldSquareLambert.pyscene').resolve():
        raise ValueError('Use the project EmeraldSquareLambert wrapper; reuse old Sponza PT')
    sun_name = os.environ.get('GI_PT_SUN', 'Day')
    if sun_name != 'Day':
        raise ValueError('This reference requires the Day directional light')
    budget = float(os.environ.get('GI_PT_BUDGET_SECONDS', '240'))
    if not math.isfinite(budget) or not SAVE_RESERVE < budget <= 260:
        raise ValueError('GI_PT_BUDGET_SECONDS must be >20 and <=260')
    seed = int(os.environ.get('GI_PT_SEED', '31001'))
    if not 0 <= seed <= 0xffffffff:
        raise ValueError('GI_PT_SEED must fit uint32')
    # Native FrameCapture avoids all Python extension dependencies.
    output.mkdir(parents=True, exist_ok=False)
    info = {
        'status': 'preparing', 'scene': str(scene_path), 'sponza': 'reuse existing reference; no new PT',
        'requested_budget_seconds': budget, 'pt_max_total_seconds': MAX_SECONDS,
        'save_sync_reserve_seconds': SAVE_RESERVE, 'sequences': 1,
        'spp_per_frame': SPP_PER_FRAME, 'seed_base': seed, 'checkpoints': [],
        'noise_qualification': False, 'noise_qualification_reason': 'Not scored; half/full difference may be scored later',
        'linear_output': 'Accumulate.output; no exposure or tone mapping applied',
        'preparation_frames_count_toward_pt_total': True,
        'budget_policy': 'Load/setup, first shader/PT frame, sampling, GPU waits and saves share the total wall budget. No automatic extension.',
        'gpu_sync': 'Each renderFrame followed by graph.get_output(...).device.wait(); Device::wait submits render context with wait=true (fence wait)',
        'exr_save': 'Native FrameCapture, then device.wait and nonempty EXR size/mtime stable for one second; not a formal disk-task completion fence',
        'output_format': 'Native EXR; no Python extension dependencies',
        'shutdown_save_safety': 'SampleApp destructor calls Threading::shutdown; workers joined on shutdown',
        'source_hashes': {}, 'input_hashes': {},
        'timing': {'load_seconds': 0.0, 'preparation_sampling_seconds': 0.0,
                   'formal_sampling_seconds': 0.0, 'save_seconds': 0.0},
    }
    start = None
    frames = 0
    formal_frames = 0
    prep_frames = 0

    def metadata(name):
        info.update(frames=frames, spp=frames * SPP_PER_FRAME,
                    formal_frames=formal_frames, preparation_frames=prep_frames,
                    seed_range=[seed, seed + frames - 1] if frames else None)
        info['timing']['process_wall_seconds'] = time.perf_counter() - PROCESS_START
        if start is not None:
            info['timing']['total_seconds'] = time.perf_counter() - start
            info['pt_total_within_300_seconds'] = info['timing']['total_seconds'] <= MAX_SECONDS
        (output / name).write_text(json.dumps(info, indent=2), encoding='utf-8')

    try:
        # Hash actual scene inputs (including FBX/HDR/textures), not just the wrapper.
        # Hashing is CPU-only preflight, separately timed, before any new PT work.
        hash_start = time.perf_counter()
        asset_dir = ROOT / 'media/ORCA_EmeraldSquare/EmeraldSquare_v4_1'
        inputs = {scene_path, scene_path.with_name('EmeraldSquare.pyscene')}
        inputs.update(p for p in asset_dir.rglob('*') if p.is_file())
        for path in sorted(inputs):
            info['input_hashes'][str(path)] = sha256(path)
        sources = {Path(__file__).resolve(), ROOT / 'scripts/PTReference.py'}
        for directory in ('Source/RenderPasses/PathTracer', 'Source/RenderPasses/GBuffer',
                          'Source/RenderPasses/AccumulatePass', 'Source/RenderPasses/ToneMapper'):
            sources.update(p for p in (ROOT / directory).rglob('*') if p.is_file())
        for relative in ('Source/Falcor/Core/API/Device.cpp', 'Source/Falcor/Core/API/CopyContext.cpp',
                         'Source/Falcor/Core/API/Texture.cpp', 'Source/Falcor/Core/SampleApp.cpp',
                         'Source/Falcor/Scene/Scene.cpp', 'Source/Falcor/Scene/Lights/Light.cpp',
                         'Source/Falcor/Scene/Lights/EnvMap.cpp'):
            sources.add(ROOT / relative)
        info['source_hashes'] = {str(p): sha256(p) for p in sorted(sources)}
        info['timing']['input_hash_seconds'] = time.perf_counter() - hash_start

        start = time.perf_counter()
        # The requested budget is an end-to-end target, not 240 seconds PLUS
        # compilation, loading and saving. Keep another 40 seconds below 300.
        sample_deadline = start + budget - SAVE_RESERVE
        g = runpy.run_path(str(ROOT / 'scripts/PTReference.py'))['PTReference']
        g.updatePass('Visibility', {'adjustShadingNormals': True})
        g.updatePass('Accumulate', {'enabled': True, 'autoReset': False,
                                    'precisionMode': 'SingleCompensated'})
        g.unmarkOutput('Display.dst')
        for channel in ('Accumulate.output', 'Visibility.normW', 'Visibility.posW', 'Visibility.mask'):
            g.markOutput(channel)
        m.addGraph(g)
        m.setActiveGraph(g)
        load_start = time.perf_counter()
        m.loadScene(str(scene_path))
        info['timing']['load_seconds'] = time.perf_counter() - load_start
        m.clock.pause()
        scene = m.scene
        info['camera_default'] = camera_record(scene.camera)
        scene.animated = False
        scene.camera.animated = False
        lights = list(scene.lights)
        candidates = [light for light in lights if light.name == sun_name]
        if len(candidates) != 1 or not isinstance(candidates[0], DirectionalLight):
            raise RuntimeError('Expected exactly one DirectionalLight named Day')
        sun = candidates[0]
        for light in lights:
            light.animated = False
            light.active = light.name == sun_name
        sun.intensity = float3(50.0)
        settings = scene.renderSettings
        settings.useAnalyticLights = True
        settings.useEmissiveLights = False
        settings.useEnvLight = False
        scene.renderSettings = settings
        environment = scene.envMap
        if environment is not None:
            environment.intensity = 0.0  # EnvMap.intensity is a real read/write binding.
            if float(environment.intensity) != 0.0:
                raise RuntimeError('Failed to disable environment intensity')
        info['environment'] = {'present_before_detach': environment is not None, 'intensity': 0.0,
                               'path': str(environment.path) if environment is not None else None,
                               'useEnvLight': scene.renderSettings.useEnvLight}
        scene.envMap = None
        info['environment']['present'] = scene.envMap is not None
        info['lights'] = [dict(name=l.name, type=type(l).__name__, active=l.active,
                               intensity=vector(l.intensity),
                               direction=vector(l.direction) if hasattr(l, 'direction') else None)
                          for l in lights]
        if sum(bool(l.active) for l in lights) != 1 or vector(sun.intensity) != [50.0] * 3:
            raise RuntimeError('Single white Day=50 light verification failed')
        info['render_settings'] = {'useAnalyticLights': scene.renderSettings.useAnalyticLights,
                                   'useEmissiveLights': scene.renderSettings.useEmissiveLights,
                                   'useEnvLight': scene.renderSettings.useEnvLight}
        pt = g.getPass('PT')
        pt.useFixedSeed = True
        g.getPass('Accumulate').reset()
        info['pt_properties'] = dict(pt.properties)
        info['visibility_adjust_shading_normals'] = True
        info['accumulation_precision'] = 'SingleCompensated'
        if time.perf_counter() >= sample_deadline:
            raise RuntimeError('Preparation exhausted sampling allowance; no PT frame submitted')

        def render_one():
            nonlocal frames
            if seed + frames > 0xffffffff:
                raise RuntimeError('Fixed seed range exhausted')
            pt.fixedSeed = seed + frames
            before = time.perf_counter()
            renderFrame()
            # renderFrame itself is not a GPU completion fence. The output
            # Resource exposes the SAME graph device, not a new Device instance.
            g.get_output('Accumulate.output').device.wait()
            frames += 1
            return time.perf_counter() - before

        m.frameCapture.outputDir = str(output)
        m.frameCapture.captureAllOutputs = False
        pending_files = set()

        def wait_saved(paths):
            # GPU completion does not join asynchronous Bitmap workers. Poll
            # nonempty native EXRs for a full second of unchanged size/mtime.
            # Bounded by the same total budget, never by extra render frames.
            previous = None
            stable_since = None
            while time.perf_counter() < start + MAX_SECONDS - 2.0:
                signature = []
                for path in paths:
                    if not path.is_file():
                        break
                    stat = path.stat()
                    if stat.st_size <= 8:
                        break
                    with path.open('rb') as stream:
                        if stream.read(4) != b'\x76\x2f\x31\x01':
                            break
                    signature.append((str(path), stat.st_size, stat.st_mtime_ns))
                now = time.perf_counter()
                if len(signature) == len(paths) and signature == previous:
                    if stable_since is not None and now - stable_since >= 1.0:
                        return
                else:
                    previous = signature
                    stable_since = now if len(signature) == len(paths) else None
                time.sleep(0.05)
            raise RuntimeError('Native EXR save did not stabilize inside total budget')

        def capture(tag, channels):
            before = time.perf_counter()
            # Keep output markings fixed: changing them can recompile/reset the
            # graph. Native capture writes all four marked outputs, without
            # executing another PT frame (captureAllOutputs MUST remain false).
            m.frameCapture.baseFilename = tag
            m.frameCapture.capture()
            texture = g.get_output('Accumulate.output')
            texture.device.wait()
            info['resolution'] = [texture.width, texture.height]
            all_channels = ('Accumulate.output', 'Visibility.normW', 'Visibility.posW', 'Visibility.mask')
            expected = []
            # The paused global clock is not assumed to have frame index zero.
            # Resolve native filenames only after they appear.
            while time.perf_counter() < start + MAX_SECONDS - 2.0:
                expected = [p for channel in all_channels
                            for p in output.glob(tag + '.' + channel + '.*.exr')]
                if len(expected) == len(all_channels):
                    break
                time.sleep(0.05)
            if len(expected) != len(all_channels):
                raise RuntimeError('Native FrameCapture did not create expected EXRs')
            pending_files.update(expected)
            wait_saved(expected)
            paths = [p.name for p in expected if any('.' + c + '.' in p.name for c in channels)]
            elapsed = time.perf_counter() - before
            info['timing']['save_seconds'] += elapsed
            info['checkpoints'].append({'tag': tag, 'files': paths, 'frames': frames,
                                        'spp': frames * SPP_PER_FRAME,
                                        'seed_range': [seed, seed + frames - 1],
                                        'formal_sampling_seconds': info['timing']['formal_sampling_seconds'],
                                        'total_seconds': time.perf_counter() - start,
                                        'save_seconds': elapsed})
            metadata('progress.json')
            return elapsed

        # Compile exactly ONE PT frame. Keep it in the SAME accumulation/seed
        # sequence; its 8 spp and wall cost are explicitly included, never hidden.
        first_seconds = render_one()
        prep_frames = 1
        info['timing']['preparation_sampling_seconds'] = first_seconds
        info['timing']['preparation_seconds'] = time.perf_counter() - start
        info['camera_rendered'] = camera_record(scene.camera)
        capture('reference-mask', ('Visibility.normW', 'Visibility.posW', 'Visibility.mask'))
        capture('reference-1', ('Accumulate.output',))
        formal_start = time.perf_counter()
        half_deadline = formal_start + max(0.0, sample_deadline - formal_start) / 2.0
        half_saved = False
        max_frame_seconds = first_seconds
        stop_reason = 'wall-clock sampling allowance reached'
        while True:
            now = time.perf_counter()
            # Conservative admission: two times the slowest measured frame,
            # minimum 2 seconds; no high-spp goal, no queued asynchronous batches.
            guard = max(2.0, 2.0 * max_frame_seconds)
            if now + guard >= sample_deadline:
                break
            elapsed = render_one()
            formal_frames += 1
            info['timing']['formal_sampling_seconds'] += elapsed
            max_frame_seconds = max(max_frame_seconds, elapsed)
            if not half_saved and time.perf_counter() >= half_deadline:
                capture('reference-half', ('Accumulate.output',))
                half_saved = True
        if not half_saved:
            # A slow shader/first frame can consume the allowance. Do not render
            # more to manufacture a half: disclose identical checkpoints instead.
            capture('reference-half', ('Accumulate.output',))
        capture('reference-final', ('Accumulate.output',))
        info['half_full_identical_sample_count'] = (
            next(c['frames'] for c in info['checkpoints'] if c['tag'] == 'reference-half') == frames)
        info['timing']['formal_wall_seconds_including_saves'] = time.perf_counter() - formal_start
        info['timing']['max_synchronized_frame_seconds'] = max_frame_seconds
        info['completion_reason'] = stop_reason
        final_wait_start = time.perf_counter()
        wait_saved(list(pending_files))
        info['timing']['save_seconds'] += time.perf_counter() - final_wait_start
        info['status'] = 'complete'
        metadata('progress.json')
        if info['timing']['total_seconds'] > MAX_SECONDS:
            raise RuntimeError('Actual total exceeded 300 seconds; do not accept this reference')
        metadata('complete.json')
    except Exception:
        info['status'] = 'failed'
        info['error'] = traceback.format_exc()
        metadata('failure.json')
        raise


try:
    main()
except Exception:
    traceback.print_exc()
    exit(1)
else:
    exit(0)
