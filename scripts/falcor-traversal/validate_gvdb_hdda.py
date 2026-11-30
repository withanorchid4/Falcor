"""Generate synthetic GPU inputs; independently score with double voxel-box tests.
Run prepare, Mogwai gvdb_hdda_qa.py, then score. Keeps all outputs in build/.
"""
import argparse,hashlib,json,struct
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'build/gvdb-port/qa'
def prepare():
    OUT.mkdir(parents=True,exist_ok=True); rng=np.random.default_rng(1130)
    for case,dims in enumerate(((1,1,1),(13,11,7),(73,17,9),(65,9,7),(129,3,2))):
      for pattern in range(4):
        d=np.array(dims);n=int(np.prod(d));occ=np.zeros(n,dtype=np.uint32)
        if pattern==1:occ[:]=1
        if pattern==2:occ[-1]=1
        if pattern==3:occ=(rng.random(n)<.08).astype(np.uint32)
        starts=rng.uniform(-d,d*2,(512,3)).astype(np.float32);dirs=rng.normal(size=(512,3));dirs/=np.linalg.norm(dirs,axis=1)[:,None]
        rays=list(zip(starts,dirs))
        for axis in range(3):
          for sign in (-1,1):
            for start in (d*.5,np.zeros(3),d.astype(float),d*.5+np.eye(3)[axis]*d[axis]*2):
              dr=np.zeros(3);dr[axis]=sign;rays.append((start,dr))
        for sign in (-1,1):rays.append((d*.5,np.array([sign]*3)/np.sqrt(3)))
        rays=np.array([[*a,0,*b,0] for a,b in rays],dtype=np.float32)
        # Non-unit cell and shifted origin exercise the production coordinate adapter.
        cell=np.float32((1,.2,.17,.4,.04)[case]);lo=np.array((2.25,-3.5,1.125),np.float32)
        rays[:,:3]=lo+(rays[:,:3]-.5)*cell
        bits=np.zeros((n+31)//32,np.uint32)
        for i in np.flatnonzero(occ):bits[i//32]|=np.uint32(1)<<np.uint32(i%32)
        name=OUT/f'{case}-{pattern}'
        name.with_suffix('.input').write_bytes(struct.pack('<4If3f',*dims,len(rays),cell,*lo)+rays.tobytes()+bits.tobytes())
        np.savez(name.with_suffix('.npz'),dims=d,cell=cell,lo=lo,rays=rays,occ=occ)
    # Large t makes the upstream epsilon round away; this guards coordinate-led ascent.
    dims=(129,3,2);cell=np.float32(1);lo=np.zeros(3,np.float32)
    occ=np.zeros(np.prod(dims),np.uint32)
    occ[0]=1;occ[128+129]=1
    rays=np.array([
        [-100000.5,1.,0.,0.,1.,0.,0.,0.],
        [100128.5,1.,0.,0.,-1.,0.,0.,0.],
        [-.5,-.5,-.5,0.,1.,1.,1.,0.],
        [0.,0.,0.,0.,0.,0.,0.,0.],
    ],np.float32)
    bits=np.zeros((len(occ)+31)//32,np.uint32)
    for i in np.flatnonzero(occ):bits[i//32]|=np.uint32(1)<<np.uint32(i%32)
    name=OUT/'regression'
    name.with_suffix('.input').write_bytes(struct.pack('<4If3f',*dims,len(rays),cell,*lo)+rays.tobytes()+bits.tobytes())
    np.savez(name.with_suffix('.npz'),dims=dims,cell=cell,lo=lo,rays=rays,occ=occ)

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def box_oracle(lower,upper,origin,direction):
    near=np.zeros(len(lower));far=np.full(len(lower),np.inf)
    if not np.any(direction):return False,None,None
    for axis in range(3):
        if direction[axis]==0:
            far[(origin[axis]<lower[:,axis])|(origin[axis]>=upper[:,axis])]=-np.inf
        else:
            aa=(lower[:,axis]-origin[axis])/direction[axis]
            bb=(upper[:,axis]-origin[axis])/direction[axis]
            near=np.maximum(near,np.minimum(aa,bb));far=np.minimum(far,np.maximum(aa,bb))
    valid=far>near
    if not valid.any():return False,None,None
    candidates=np.flatnonzero(valid);j=candidates[np.argmin(near[valid])]
    return True,float(near[j]),[float(near[j]),float(far[j])]

def score():
    from gvdb_hdda_reference import reference
    expected={f'{case}-{pattern}' for case in range(5) for pattern in range(4)}|{'regression'}
    found={p.stem for p in OUT.glob('*.npz')}
    assert found==expected,dict(missing=sorted(expected-found),unexpected=sorted(found-expected))
    records=[];failures=[];files={}
    for path in sorted(OUT.glob('*.npz')):
        with np.load(path) as a:
            dims=a['dims'];rays=a['rays'];cell=float(a['cell']);lo=a['lo']
            required=4 if path.stem=='regression' else 538
            assert rays.shape==(required,8),path
            output=path.with_suffix('.output');raw=output.read_bytes()
            assert len(raw)==required*16,(path,len(raw))
            result=np.frombuffer(raw,np.float32).reshape(-1,4)
            assert np.isfinite(result).all() and not result[:,3].any(),path
            assert np.isin(result[:,2],(0.,1.)).all(),path
            bits=np.zeros((len(a['occ'])+31)//32,np.uint32)
            for j in np.flatnonzero(a['occ']):bits[j//32]|=np.uint32(1)<<np.uint32(j%32)
            packed=struct.pack('<4If3f',*dims,len(rays),cell,*lo)+rays.tobytes()+bits.tobytes()
            assert path.with_suffix('.input').read_bytes()==packed,('NPZ/input mismatch',path)
            ref=reference(a)
            bad=np.flatnonzero((result[:,2]!=ref[:,2])|(result[:,3]!=ref[:,3])|
                ((result[:,2]>0)&(np.abs(result[:,0]-ref[:,0])>1e-4)))
            if len(bad):failures.append(dict(case=path.stem,referenceDifferences=[dict(rayIndex=int(i),ray=rays[i].tolist(),gpu=result[i].tolist(),reference=ref[i].tolist()) for i in bad]))
            if path.stem=='regression':
                assert result[0,2]==1 and abs(float(result[0,0])-100128.)<=.02,('large-t ascent regression',result[0])
                assert result[3,2]==0,('zero ray regression',result[3])
            ids=np.flatnonzero(a['occ']);vox=np.array([ids%dims[0],ids//dims[0]%dims[1],ids//(dims[0]*dims[1])]).T
            lower=lo.astype(float)+(vox-.5)*cell;upper=lower+cell
            details=[];mismatch=0;maxerr=0;falsehit=0
            for i,ray in enumerate(rays):
                world=box_oracle(lower,upper,ray[:3].astype(float),ray[4:7].astype(float))
                # The shader rounds world->index in float32. This second independent
                # oracle isolates transform rounding from the traversal algorithm.
                pos=((ray[:3]-lo)/np.float32(cell)+np.float32(.5)).astype(np.float32)
                index=box_oracle(vox.astype(float),vox.astype(float)+1,pos.astype(float),ray[4:7].astype(float))
                if index[0]:index=(True,index[1]*cell,[t*cell for t in index[2]])
                gpuHit=bool(result[i,2]);hit,near,interval=world
                mismatch+=hit!=gpuHit;falsehit+=gpuHit and not hit
                error=abs(float(result[i,0])-near) if hit and gpuHit else None
                if error is not None:maxerr=max(maxerr,error)
                if hit!=gpuHit or (error is not None and error>1e-5):
                    indexAgrees=index[0]==gpuHit and (not gpuHit or abs(float(result[i,0])-index[1])<=1e-5)
                    classification='world_to_float_index_rounding' if indexAgrees else 'documented_traversal_vs_geometry_difference'
                    details.append(dict(rayIndex=i,ray=ray.tolist(),indexOrigin=pos.tolist(),gpu=result[i].tolist(),
                        worldOracle=dict(hit=hit,expectedT=near,interval=interval),
                        floatIndexOracle=dict(hit=index[0],expectedT=index[1],interval=index[2]),classification=classification))
            records.append(dict(case=path.stem,rays=len(rays),referenceDifferences=len(bad),oracleHitDifferences=mismatch,
                maxDepthDifference=maxerr,falseHits=falsehit,geometryDifferences=details))
            for q in (path,path.with_suffix('.input'),output):files[str(q.relative_to(ROOT))]=digest(q)
    sources={}
    for q in [ROOT/'Source/RenderPasses/RayTraversalExperiment'/n for n in ('HDDA.slang','GVDBHDDAQA.cs.slang','Build.cs.slang','Common.slang','RayTraversalExperiment.cpp')]+[Path(__file__),Path(__file__).with_name('gvdb_hdda_reference.py')]:
        sources[str(q.relative_to(ROOT))]=digest(q)
    dll=ROOT/'build/gvdb-port/runtime/plugins/RayTraversalExperiment.dll'
    if dll.exists():sources[str(dll.relative_to(ROOT))]=digest(dll)
    report=dict(passed=not failures,gate='CPU documented GVDB port semantics: hit/flags exact; hit t absolute tolerance 1e-4; world geometry differences disclosed separately',
        provenance='Hashes captured at scoring time; this does not independently prove the DLL was built from these sources.',
        fixtures=files,sources=sources,failures=failures,cases=records)
    (OUT/'oracle.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(dict(passed=not failures,cases=len(records),rays=sum(r['rays'] for r in records),referenceDifferenceCases=len(failures),worldOracleHitDifferences=sum(r['oracleHitDifferences'] for r in records)),indent=2))
    assert not failures,('GVDB CPU reference mismatch; see oracle.json',len(failures))
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['prepare','score']);args=parser.parse_args()
    prepare() if args.action=='prepare' else score()
