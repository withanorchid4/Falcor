"""Finite-ceiling diffuse reference by area quadrature, not path tracing."""
from pathlib import Path
import argparse, json
import numpy as np
from check_temporal_reprojection_smoke import read_exr


def ceiling_reference(positions, order):
    # Unit-radiance square ceiling at y=100, x/z in [-100,100], Lambert rho=.5.
    # L_o = rho/pi * integral_A h^2 / r^4 dA. Walls are black delta materials.
    nodes,weights=np.polynomial.legendre.leggauss(order)
    nodes,weights=nodes*100,weights*100
    area_weights=weights[:,None]*weights[None,:]
    points=positions.reshape(-1,3).astype(np.float64)
    result=np.empty(len(points))
    for begin in range(0,len(points),256):
        p=points[begin:begin+256]
        dx=p[:,0,None,None]-nodes[None,:,None]
        dz=p[:,2,None,None]-nodes[None,None,:]
        h2=(100-p[:,1,None,None])**2
        result[begin:begin+len(p)]=.5/np.pi*np.sum(area_weights*h2/(dx*dx+dz*dz+h2)**2,axis=(1,2))
    return result.reshape(positions.shape[:2])


def check(directory):
    directory=Path(directory)
    configuration=json.loads((directory/'configuration.json').read_text())
    convergence=json.loads((directory/'convergence.json').read_text())
    def read(tag,channel):
        files=list(directory.glob(tag+'.'+channel+'.*.exr'))
        assert len(files)==1,(tag,channel)
        return read_exr(files[0])[30:90,40:120,:3].astype(np.float64)
    positions=read('static-001','Visibility.posW')
    reference=ceiling_reference(positions,64)
    quadrature_error=float(np.max(abs(reference-ceiling_reference(positions,32))))
    assert quadrature_error<1e-9,quadrature_error
    luma=np.array([.2126,.7152,.0722])
    rows=[]
    for checkpoint in convergence['checkpoints']:
        image=read(checkpoint['tag'],'Accumulate.output')
        error=image@luma-reference
        rms=float(np.sqrt(np.mean(error*error)))
        rows.append({'frames':checkpoint['frames'],'rmsError':rms,'relativeRMS':rms/float(reference.mean()),
                     'absoluteErrorP95':float(np.quantile(abs(error),.95)),'mean':float(np.mean(image)),
                     'referenceMean':float(reference.mean())})
    assert rows[-1]['rmsError']<rows[0]['rmsError']*.5,rows
    report={'mode':configuration['mode'],'halfResolution':configuration['halfResolution'],
            'quadratureDifference':quadrature_error,'checkpoints':rows,'staticSeconds':convergence['seconds'],
            'note':'Controlled Lambert ceiling scene; analytic area integral, no PT. Finite-sample error is not literally zero noise.'}
    (directory/'convergence-checked.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    check(parser.parse_args().directory)
