"""Independent interval-reference checks and tight CPU ST cross-checks."""
import json
from pathlib import Path
import numpy as np
from benchmark import exact_reference, cpu_sdf, houses, camera


def main():
    positions=np.array([[20,0,0,0]],np.float32)
    cases=[([20,0,15],[0,0,-1],4.5),([0,0,15],[0,0,-1],15),
           ([20,0,15],[0,0,1],np.inf),([28,0,2],[-1,0,0],3),
           ([20,0,1],[1,0,0],4),([20,0,1],[-1,0,0],np.inf)]
    rays=np.zeros((len(cases),2,4),np.float32)
    for i,(o,d,expected) in enumerate(cases): rays[i,0,:3]=o; rays[i,1,:3]=d
    actual=exact_reference(rays,positions)
    # Last ray exits through the door; with no other house and no downward component it misses.
    np.testing.assert_allclose(actual,[c[2] for c in cases],atol=1e-10)
    # Check whole-village first intersections against a separate high-accuracy CPU ST.
    rng=np.random.default_rng(1204)
    rays=camera('overview',320,180)[rng.choice(320*180,128,replace=False)]
    positions=houses(); ref=exact_reference(rays,positions)
    t=np.zeros(len(rays)); active=np.ones(len(rays),bool)
    samples=np.zeros(len(rays),int)
    for _ in range(20000):
        ids=np.flatnonzero(active)
        if not len(ids): break
        value=cpu_sdf(rays[ids,0,:3].astype(float)+rays[ids,1,:3]*t[ids,None],positions)
        samples[ids]+=1
        done=value<1e-10
        active[ids[done]]=False
        t[ids[~done]]+=value[~done]
    if active.any(): raise AssertionError('CPU reference ST did not converge')
    error=np.abs(t-ref)
    assert error.max()<1e-6,error.max()
    print(json.dumps(dict(primitive_cases=len(cases),cpu_st_crosscheck_rays=len(rays),
                         max_depth_error=float(error.max()),max_samples=int(samples.max())),indent=2))


if __name__=='__main__': main()
