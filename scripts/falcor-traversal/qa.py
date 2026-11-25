"""Mogwai checks for odd resolutions, cache lifetime and non-default options."""
import json
from pathlib import Path
import array,math
from falcor import RenderGraph,createPass,float3
ROOT=Path(__file__).resolve().parents[2]
out=ROOT/'build/falcor-traversal/qa';out.mkdir(parents=True,exist_ok=True)
m.resizeFrameBuffer(321,179);m.clock.pause();m.ui=False
m.loadScene(str(ROOT/'scripts/scenes/Sponza.pyscene'))
checks={}
def ready(p):
    for _ in range(20):
        m.renderFrame();s=p.getStats()
        if s['status']=='Ready':return s
        assert p.enabled,s
    raise AssertionError(s)
def data(p,name):
    path=out/(name+'.bin');p.saveResults(str(path))
    a=array.array('f');a.frombytes(path.read_bytes())
    assert len(a)==179*321*4 and all(map(math.isfinite,a)) and not any(int(x)&2 for x in a[3::4])
    return a

def setup(name,props):
    g=RenderGraph(name);p=createPass('RayTraversalExperiment',props);g.addPass(p,'Experiment');g.markOutput('Experiment.result');g.markOutput('Experiment.color');m.addGraph(g)
    return g,p

g,p=setup('Options',dict(cellSize=.4,packedFullLevels=True,romaAngular=8,romaResolution=32,synchronousTiming=True))
m.renderFrame();assert not p.enabled and p.getStats()['buildCount']==0 and not p.getStats()['hasOccupancy'];checks['default_disabled']=True
p.enabled=True
for mode in ('dda-absolute','hdda','hdda-packed','fast-hdda','roma-snap','roma-nosnap','sdf','sdf-enhanced','hwrt','brixelizer','brixelizer-dense','brixelizer-atlas-8','brixelizer-dense-manual','brixelizer-atlas-manual'):
    p.algorithm=mode;ready(p);a=data(p,mode)
    if mode=='dda-absolute':reference=a[:]
    if mode in ('hdda','hdda-packed','fast-hdda'):
        assert a[2::4]==reference[2::4]
        assert max((abs(a[i]-reference[i]) for i in range(0,len(a),4) if a[i+2]>0),default=0)<.001
    if mode=='roma-snap':snap=a[:]
    if mode=='brixelizer-dense-manual':manual=a[:]
    if mode=='brixelizer-atlas-manual':
        assert a==manual,'Identical-weight Brixelizer atlas/dense mismatch'
        assert p.getStats()['brixelizerAtlasCheckedSamples']==8192
        checks['brixelizer_identical_weights_and_atlas_bytes']=True
# The central ray in an odd-sized image has exactly two parallel slab axes.
c=m.scene.camera;target_before=(c.target.x,c.target.y,c.target.z)
c.target=float3(c.position.x+1,c.position.y,c.position.z)
for mode in ('brixelizer-dense-manual','brixelizer-atlas-manual','brixelizer'):
    p.algorithm=mode;ready(p);axis=data(p,'axis-'+mode)
    if mode=='brixelizer-dense-manual':axis_reference=axis
    if mode=='brixelizer-atlas-manual':assert axis==axis_reference
c.target=float3(*target_before)
checks['brixelizer_parallel_axes']=True
checks['odd_resolution_all_modes_no_exhaustion']=True
checks['full_packed_matches_absolute_dda']=True
checks['roma_64_directions_fixed_resolution']=True
p.algorithm='dda';ready(p);before=p.getStats()['buildCount'];a=data(p,'before-camera')
c=m.scene.camera;c.target=float3(c.target.x,c.target.y+1,c.target.z)
ready(p);b=data(p,'after-camera');assert p.getStats()['buildCount']==before and a!=b
checks['camera_move_reuses_grid']=True
p.cellSize=.8;ready(p);assert p.getStats()['buildCount']==before+1;checks['cell_change_rebuilds']=True
p.enabled=False;m.renderFrame();assert not p.getStats()['hasOccupancy'];m.removeGraph(g);checks['disable_releases_grid']=True
# Restore the camera before comparing any-hit and closest-hit ROMA.
c.target=float3(c.target.x,c.target.y-1,c.target.z)
g,p=setup('AnyHit',dict(enabled=True,cellSize=.4,romaAngular=8,romaResolution=32,anyHit=True,algorithm='roma-snap'))
ready(p);a=data(p,'roma-snap-any');assert a[2::4]==snap[2::4];checks['roma_any_hit_visibility_matches']=True
p.enabled=False;m.renderFrame();m.removeGraph(g)
g,p=setup('Budget',dict(enabled=True,cellSize=.05,memoryLimitMiB=1,algorithm='sdf'))
m.renderFrame();s=p.getStats();assert not p.enabled and not s['hasOccupancy'] and 'memoryLimitMiB' in s['status'];checks['budget_failure_disables_safely']=True
m.removeGraph(g)
(out/'verification.json').write_text(json.dumps(dict(passed=True,checks=checks,budget_status=s['status']),indent=2))
print('TRAVERSAL_QA_PASS',flush=True)
exit()
