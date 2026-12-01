"""Identical before/after WorldCache captures; run inside Mogwai (no NRD)."""
from falcor import *
from pathlib import Path
import os, json, runpy, traceback, time, hashlib
R = Path(__file__).resolve().parents[2]
O = Path(os.environ['WC_UPGRADE_OUTPUT']); O.mkdir(parents=True, exist_ok=False)
WARM = int(os.environ.get('WC_UPGRADE_WARMUP', '2048'))
COUNT = int(os.environ.get('WC_UPGRADE_FRAMES', '4096'))
PTFRAMES = int(os.environ.get('WC_UPGRADE_PT_FRAMES', '512'))
DO_PT = os.environ.get('WC_UPGRADE_PT', '1') == '1'
info = {'warmup': WARM, 'frames': COUNT, 'pt_frames_per_sequence': PTFRAMES, 'pt_spp_per_frame': 8,
        'started': time.time(), 'runs': {}, 'source_hashes': {}}
for p in (R/'Source/RenderPasses/RTXGIDDGI').glob('*'):
    if p.is_file(): info['source_hashes'][p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
def save(stage):
    info['stage'] = stage
    (O/'progress.json').write_text(json.dumps(info, indent=2), encoding='utf-8')
def frames(n):
    for _ in range(n): renderFrame()
def capture(tag):
    m.frameCapture.baseFilename = tag; m.frameCapture.capture()
def activate(g, scene):
    g.updatePass('Accumulate', {'enabled': True, 'autoReset': False, 'precisionMode': 'SingleCompensated'})
    g.markOutput('Accumulate.output')
    m.addGraph(g); m.setActiveGraph(g)
    m.loadScene(str(R/'scripts/scenes'/f'{scene}.pyscene'))
    m.clock.pause(); m.scene.camera.animated = False
    if scene == 'SponzaLambert':
        m.scene.getLight('Atrium Point').active = True
        m.scene.getLight('Atrium Sun').active = False
    m.frameCapture.outputDir = str(O); m.frameCapture.captureAllOutputs = False
    frames(1)
def timing(name):
    m.profiler.enabled = True; frames(16)
    captures=[]
    for batch in range(3):
        m.profiler.start_capture(); frames(128)
        captures.append(m.profiler.end_capture())
    m.profiler.enabled = False
    (O/(name+'-timing.json')).write_text(json.dumps(captures), encoding='utf-8')
try:
    cfg = json.loads((R/'scripts/scenes/CornellRTXGI.json').read_text())
    cfg['directionalLight']['enabled'] = False; cfg['ceilingPointLight']['enabled'] = True
    (O/'cornell.json').write_text(json.dumps(cfg))
    os.environ['CORNELL_RTXGI_CONFIG'] = str(O/'cornell.json')
    factory = runpy.run_path(str(R/'scripts/DDGIAccumulated.py'))['render_graph_DDGIAccumulated']
    for scene in os.environ.get('WC_UPGRADE_SCENES', 'CornellLambert,SponzaLambert').split(','):
        save(scene+' setup')
        g = factory('half', world_cache=True)
        p = g.getPass('WorldCache')
        p.set_properties({'useWRC': False, 'useRTXDI': False, 'restirGather': False,
                          'jitterHalfGather': False, 'gatherSpecular': False,
                          'worldCacheDensity': 20., 'worldCacheDownsample': 8,
                          'worldCacheBounces': 3, 'worldCacheHistory': 16, 'worldCacheMaxIntensity': 0.})
        activate(g, scene)
        info.setdefault('conditions', {})[scene] = {'camera_aspect': float(m.scene.camera.aspectRatio),
            'focal_length': float(m.scene.camera.focalLength), 'frame_height': float(m.scene.camera.frameHeight),
            'camera_position': [m.scene.camera.position.x,m.scene.camera.position.y,m.scene.camera.position.z],
            'camera_target': [m.scene.camera.target.x,m.scene.camera.target.y,m.scene.camera.target.z],
            'camera_up': [m.scene.camera.up.x,m.scene.camera.up.y,m.scene.camera.up.z], 'half_gather': True, 'jitter': False, 'gather_specular': False,
            'scene_hashes': {str(f.relative_to(R)): hashlib.sha256(f.read_bytes()).hexdigest() for f in
                [R/'scripts/scenes'/f'{scene}.pyscene', R/'scripts/scenes/CornellRTXGI.json', R/'scripts/DDGIAccumulated.py', R/'scripts/PTReference.py']},
            'cornell_config': cfg, 'timing_batches': 3, 'timing_frames': 128,
            'point_light': {'position':[0,4,0], 'intensity':[600,600,600], 'sun_active':False} if scene=='SponzaLambert' else cfg['ceilingPointLight']}
        g.markOutput('Visibility.normW'); frames(1); capture(scene+'-geometry'); g.unmarkOutput('Visibility.normW')
        acc = g.getPass('Accumulate'); acc.enabled = False
        save(scene+' warmup'); frames(WARM)
        acc.enabled = True; acc.reset()
        checkpoints = sorted(set([1, 16, 64, 256, COUNT//2, COUNT]))
        for i in range(1, COUNT+1):
            renderFrame()
            if i in checkpoints: capture(scene+'-wc-'+str(i)); save(scene+' '+str(i))
        info['runs'][scene] = {'properties': dict(p.properties), 'stats': dict(p.stats)}
        assert info['runs'][scene]['stats']['finite']
        timing(scene+'-wc')
        # Spatial/LOD motion smoke and fresh convergence capture (not mixed into static result).
        acc.enabled=False
        origin=m.scene.camera.position
        m.scene.camera.position=origin+float3(.13, 0, 0)
        frames(1); capture(scene+'-motion-1'); frames(63); capture(scene+'-motion-64')
        m.scene.camera.position=origin; frames(1)
        p.reset(); frames(16); capture(scene+'-reset-16'); frames(240); capture(scene+'-reset-256')
        m.removeGraph(g)
        if DO_PT:
            save(scene+' PT setup')
            g = runpy.run_path(str(R/'scripts/PTReference.py'))['PTReference']
            activate(g, scene)
            g.markOutput('Visibility.normW'); frames(1); capture(scene+'-mask'); g.unmarkOutput('Visibility.normW')
            pt = g.getPass('PT'); acc = g.getPass('Accumulate'); pt.useFixedSeed = True
            for name, offset in [('a',1), ('b',100001)]:
                acc.reset()
                for i in range(PTFRAMES):
                    pt.fixedSeed = offset+i; renderFrame()
                    if i+1 in [PTFRAMES//2, PTFRAMES]: capture(scene+'-pt-'+name+'-'+str((i+1)*8))
                    if (i+1)%128 == 0: save(scene+' PT '+name+' '+str(i+1))
            m.removeGraph(g)
        save(scene+' complete')
    info['elapsed_seconds'] = time.time()-info['started']
    (O/'complete.json').write_text(json.dumps(info, indent=2), encoding='utf-8')
except Exception:
    (O/'failure.txt').write_text(traceback.format_exc(), encoding='utf-8')
finally:
    exit()
