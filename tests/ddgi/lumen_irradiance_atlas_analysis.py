"""Deterministic single-probe math analysis, not a GPU error decomposition."""
from pathlib import Path
import argparse,json
import numpy as np

def basis(n):
    x,y,z=np.moveaxis(np.asarray(n,dtype=np.float64),-1,0)
    return np.stack((np.full_like(x,.282095),-.488603*y,.488603*z,-.488603*x,
        1.092548*x*y,-1.092548*y*z,.315392*(3*z*z-1),-1.092548*x*z,.546274*(x*x-y*y)),axis=-1)

def direction(uv):
    u,v=np.asarray(uv)*2-1
    d=1-abs(u)-abs(v);r=1-abs(d)
    phi=0 if r==0 else np.pi*.25*((abs(v)-abs(u))/r+1)
    f=r*np.sqrt(max(0,2-r*r))
    return np.array([f*np.sign(u)*abs(np.cos(phi)),f*np.sign(v)*abs(np.sin(phi)),np.sign(d)*(1-r*r)])

def analyze(order=128):
    nodes,weights=np.polynomial.legendre.leggauss(order)
    x,z=np.meshgrid(nodes*100,nodes*100,indexing='ij')
    area=np.outer(weights*100,weights*100)
    radius=np.sqrt(x*x+10000+z*z)
    n=np.stack((x/radius,100/radius,z/radius),axis=-1)
    solid_angle=area*100/radius**3
    sh=np.sum(basis(n)*solid_angle[...,None],axis=(0,1))
    bands=np.array([np.pi]+[2*np.pi/3]*3+[np.pi/4]*5)
    evaluate=lambda normal:float(np.sum(sh*basis(normal)*bands)/np.pi)
    reference=float(np.sum(n[...,1]*solid_angle)/np.pi)
    direct=evaluate([0,1,0])
    # At +Y inverse mapping gives uv=(.5,1). The four hardware bilinear taps
    # fold through the one-texel border into these two symmetric interior taps.
    taps=[direction([2.5/6,5.5/6]),direction([3.5/6,5.5/6])]
    atlas=float(np.mean([evaluate(n) for n in taps]))
    return {'quadratureOrder':order,'referenceIrradianceOverPi':reference,
        'directSHIrradianceOverPi':direct,'atlasIrradianceOverPi':atlas,
        'atlasOverDirectSH':atlas/direct,'atlasOverReference':atlas/reference,
        'sampleNormals':[n.tolist() for n in taps],
        'note':'Ideal center probe, continuous unit-radiance finite ceiling. No tracing/scatter/spatial/temporal/AO/quantization. Not a decomposition of actual GPU error.'}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();result=analyze();args.output.write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
