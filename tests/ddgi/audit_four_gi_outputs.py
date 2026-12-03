"""Read-only integrity checks for the finished four-GI experiment."""
from pathlib import Path
import json,hashlib
R=Path(__file__).resolve().parents[2]
O=R/'build/four-gi-scenes-20261202'
results={}
for scene in ('sponza','emerald'):
    d=O/scene
    c=json.loads((d/'complete.json').read_text(encoding='utf-8'))
    verification=json.loads((d/'input-verification.json').read_text(encoding='utf-8'))
    assert not verification['changed'],verification
    assert not (d/'failure.txt').exists()
    assert set(c['runs'])=={'worldcache','sharc','kajiya','amdgi12'}
    for method,run in c['runs'].items():
        lights=run['lighting']['after'];active=[l for l in lights if l['active']]
        assert len(active)==1 and active[0]['intensity']==[50.,50.,50.],active
        assert run['lighting']['environment_map'] is None
        assert run['initial']['camera']==run['final']['camera']
        assert run['initial']['lights']==run['final']['lights']
        t=json.loads((d/(method+'-timing.json')).read_text(encoding='utf-8'))
        assert len(t)==3
        for label in ('single','accum-1','accum-8192','accum-16384'):
            assert len(list(d.glob(method+'-'+label+'.Accumulate.output.*.exr')))==1
        ns=O/'nsight'/scene/method
        assert len(list(ns.glob('*.ngfx-gputrace')))==1
        v=json.loads((ns/'trace-input-verification.json').read_text(encoding='utf-8'))
        assert not v['changed']
        workload=json.loads((ns/'workload/complete.json').read_text(encoding='utf-8'))
        assert workload['lighting']['after']==run['lighting']['after']
        assert workload['initial']['camera']==run['initial']['camera']
        assert workload['initial']['properties']==run['initial']['properties']
    results[scene]={'methods':4,'single_directional_50':True,'environment_removed':True,
                   'camera_light_and_properties_match_nsight':True,'input_hashes_stable':True}
pt=json.loads((O/'emerald-reference-r2/complete.json').read_text(encoding='utf-8'))
assert pt['timing']['total_seconds']<=300 and pt['pt_total_within_300_seconds']
benchmark_camera=json.loads((O/'emerald/complete.json').read_text(encoding='utf-8'))['runs']['worldcache']['initial']['camera']
for key in ('position','target','up','focalLength','frameHeight'):
    assert pt['camera_rendered'][key]==benchmark_camera[key],(key,pt['camera_rendered'][key],benchmark_camera[key])
assert [l for l in pt['lights'] if l['active']][0]['intensity']==[50.,50.,50.]
assert not pt['environment']['present']
results['new_pt_total_seconds']=pt['timing']['total_seconds']
(O/'integrity-audit.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
print(json.dumps(results,indent=2))
