"""Check GPU DDA against independent ray/occupied-box intersections, not a CPU DDA."""
import json
import argparse
from traversal_schemes import SCHEMES
from traversal_schemes.common import BuildContext, compile_scheme
from pathlib import Path
import numpy as np
import wgpu


def reference(occupancy,origins,directions,lo,cell):
    z,y,x=np.nonzero(occupancy)
    centers=np.stack((x,y,z),axis=-1)*cell+lo
    best=np.full(len(origins),np.inf)
    for center in centers:
        near=np.zeros(len(origins));far=np.full(len(origins),np.inf);valid=np.ones(len(origins),bool)
        for axis in range(3):
            d=directions[:,axis];o=origins[:,axis];zero=d==0
            lower=center[axis]-.5*cell;upper=center[axis]+.5*cell
            valid&=~zero|((o>=lower)&(o<upper))
            aa=np.divide(lower-o,d,out=np.full_like(d,-np.inf),where=~zero)
            bb=np.divide(upper-o,d,out=np.full_like(d,np.inf),where=~zero)
            near=np.maximum(near,np.minimum(aa,bb));far=np.minimum(far,np.maximum(aa,bb))
        # Half-open cells; ignore cells touched only at a corner/edge instant.
        valid&=far>near
        best=np.minimum(best,np.where(valid,near,np.inf))
    return best


def main():
    p=argparse.ArgumentParser();p.add_argument('--scheme',choices=list(SCHEMES));p.add_argument('--hdda',action='store_true');p.add_argument('--packed-hdda',action='store_true');p.add_argument('--absolute-times',action='store_true');p.add_argument('--fast-hdda',action='store_true');p.add_argument('--packed-full-levels',action='store_true');p.add_argument('--grid-size',type=int,nargs=3);a=p.parse_args()
    if a.scheme:
        if a.hdda or a.packed_hdda or a.fast_hdda:
            p.error('--scheme cannot be combined with legacy scheme flags')
        if a.packed_full_levels and a.scheme!='hdda-packed':
            p.error('--packed-full-levels applies only to hdda-packed')
        a.hdda=a.scheme!='dda';a.packed_hdda=a.scheme in ('hdda-packed','fast-hdda');a.fast_hdda=a.scheme=='fast-hdda'
    if a.fast_hdda and a.packed_full_levels: p.error('FastHDDA uses compact levels')
    if a.fast_hdda: a.packed_hdda=True
    if a.packed_full_levels: a.packed_hdda=True
    if a.packed_hdda: a.hdda=True
    scheme_name=a.scheme or ('fast-hdda' if a.fast_hdda else 'hdda-packed' if a.packed_hdda else 'hdda' if a.hdda else 'dda')
    extended_cases=a.hdda or a.scheme is not None
    if a.absolute_times and scheme_name!='dda': p.error('--absolute-times applies only to dda')
    adapter=next(x for x in wgpu.gpu.enumerate_adapters_sync() if '5070' in str(x.info))
    device=adapter.request_device_sync(required_features=['timestamp-query'])
    dims=np.array(a.grid_size if a.grid_size is not None else ([73,17,9] if extended_cases else [7,5,6]));nx,ny,nz=map(int,dims)
    if np.any(dims<1): p.error("Grid dimensions must be positive")
    lo=np.zeros(3);cell=1.0
    rng=np.random.default_rng(20261124)
    origins=rng.uniform(-3,dims+3 if extended_cases else 9,(4096,3));directions=rng.normal(size=(4096,3))
    boundary_origins=([[0,0,0],[7.5,7.5,7.5],[63.5,8,3],[-.5,8,3],[-1,-1,-1],[72,16,8]] if extended_cases else [[0,0,0],[.5,.5,.5],[6.5,2,3],[-.5,2,3],[-1,-1,-1],[10,10,10]])
    origins=np.concatenate((origins,boundary_origins*8))
    explicit=np.array([[1,0,0],[-1,0,0],[0,1,0],[0,0,-1],[1,1,1],[-1,-1,-1],[1,1,0],[0,1,1]],float)
    directions=np.concatenate((directions,np.repeat(explicit,6,axis=0)))
    directions/=np.linalg.norm(directions,axis=1,keepdims=True)
    origins=origins.astype(np.float32);directions=directions.astype(np.float32)
    # Keep explicit ties in binary-exact unit grid coordinates; include -0.
    directions[-1,0]=-0.0
    rays=np.zeros((len(origins),2,4),np.float32);rays[:,0,:3]=origins;rays[:,1,:3]=directions
    sparse=(rng.random((nz,ny,nx))<.2).astype(np.uint32)
    single=np.zeros_like(sparse);single[min(2,nz-1),min(2,ny-1),min(3,nx-1)]=1
    cases={'empty':np.zeros_like(sparse),'solid':np.ones_like(sparse),'single':single,'random':sparse}
    if extended_cases:
        distant=np.zeros_like(sparse);distant[-1,-1,-1]=1
        cases.update(distant=distant,very_sparse=(rng.random(sparse.shape)<.002).astype(np.uint32))
    rows=[]
    for name,occupancy in cases.items():
        expected=reference(occupancy,origins.astype(float),directions.astype(float),lo,cell)
        expected_hit=np.isfinite(expected)
        for bitset in (False,True):
            if bitset:
                bits=np.pad(occupancy.ravel().astype(np.uint8),(0,(-occupancy.size)%32))
                data=np.packbits(bits,bitorder='little').view(np.uint32)
            else:data=occupancy.ravel()
            constants=dict(NX=nx,NY=ny,NZ=nz,WIDTH=8,HEIGHT=8,RAY_COUNT=len(origins),BITSET=str(bitset).lower(),CELL='1.0',LO='0.0,0.0,0.0')
            occ=device.create_buffer_with_data(data=data,usage=wgpu.BufferUsage.STORAGE)
            context=BuildContext(device,dict(buffer=occ,bitset=bitset,bytes=data.nbytes),dims,repeats=1,packed_full_levels=a.packed_full_levels)
            storage=SCHEMES[scheme_name].prepare(context)
            if a.hdda:
                hierarchy=storage.buffers[3];meta=storage.report
                raw=np.frombuffer(device.queue.read_buffer(hierarchy),np.uint32)
                current=occupancy
                if a.packed_hdda:
                    # Independent z/y/x -> block-local 64-bit layout conversion.
                    padded=np.pad(occupancy,((0,(-nz)%4),(0,(-ny)%4),(0,(-nx)%4)))
                    zz,yy,xx=padded.shape
                    bits=padded.reshape(zz//4,4,yy//4,4,xx//4,4).transpose(0,2,4,1,3,5).reshape(-1,64)
                    expected_words=np.packbits(bits.astype(np.uint8),axis=1,bitorder='little').copy().view(np.uint32).ravel()
                    assert np.array_equal(raw[:len(expected_words)],expected_words),'4^3 block mask mismatch'
                    edge=1
                    while edge<64:
                        z,y,x=current.shape
                        padded=np.pad(current,((0,z%2),(0,y%2),(0,x%2)))
                        current=padded.reshape((z+1)//2,2,(y+1)//2,2,(x+1)//2,2).max(axis=(1,3,5));edge*=2
                        if edge>=8:
                            bits=np.pad(current.ravel().astype(np.uint8),(0,(-current.size)%32))
                            expected_words=np.packbits(bits,bitorder='little').view(np.uint32)
                            start=meta['word_offsets'][str(edge)]
                            assert np.array_equal(raw[start:start+len(expected_words)],expected_words),'Upper bitmap mismatch'
                else:
                    start=0
                    while True:
                        z,y,x=current.shape
                        padded=np.pad(current,((0,z%2),(0,y%2),(0,x%2)))
                        reduced=padded.reshape((z+1)//2,2,(y+1)//2,2,(x+1)//2,2).max(axis=(1,3,5))
                        assert np.array_equal(raw[start:start+reduced.size],reduced.ravel())
                        start+=reduced.size;current=reduced
                        if start==len(raw): break
            constants['ABSOLUTE_TIMES']=str(a.absolute_times).lower()
            inputs=device.create_buffer_with_data(data=rays,usage=wgpu.BufferUsage.STORAGE)
            mode=compile_scheme(context,SCHEMES[scheme_name],constants,entry_point='test_main',inputs=inputs,result_count=len(origins))
            pipeline=mode['pipeline'];result=mode['result'];group=mode['group']
            expected_storage='occupancy' if scheme_name=='dda' else 'binary' if scheme_name=='hdda' else 'packed-full' if a.packed_full_levels else 'packed-compact'
            assert list(context.cache)==[expected_storage], 'A peer scheme built an unrelated structure'
            encoder=device.create_command_encoder();compute=encoder.begin_compute_pass()
            compute.set_pipeline(pipeline);compute.set_bind_group(0,group);compute.dispatch_workgroups((len(origins)+63)//64);compute.end()
            device.queue.submit([encoder.finish()])
            pixel=np.frombuffer(device.queue.read_buffer(result),np.float32).reshape(-1,4)
            hit=pixel[:,2]>0
            if not np.array_equal(hit,expected_hit):
                bad=np.flatnonzero(hit!=expected_hit)
                raise AssertionError(f'{name}, bitset={bitset}: hit mismatch at {bad[:10].tolist()}')
            error=np.abs(pixel[hit,0]-expected[hit])
            assert np.all(error<2e-4),'DDA entry depth differs from independent box intersections'
            assert not np.any(pixel[:,3]),'DDA exceeded its traversal bound'
            rows.append(dict(case=name,bitset=bitset,rays=len(origins),hits=int(hit.sum()),max_depth_error=float(error.max()) if len(error) else 0.0))
    out=Path(__file__).resolve().parents[2]/('build/fast-hdda-comparison/validation.json' if a.fast_hdda else 'build/hdda-packed-comparison/validation.json' if a.packed_hdda else 'build/hdda-comparison/validation.json' if a.hdda else ('build/hdda-comparison/absolute-dda-validation.json' if a.absolute_times else 'build/dda-comparison/validation.json'))
    if a.scheme: out=Path(__file__).resolve().parents[2]/'build/traversal-validation'/scheme_name/'validation.json'
    if a.packed_full_levels: out=out.parent/'full-levels'/out.name
    if a.grid_size is not None: out=out.with_name('validation-'+ 'x'.join(map(str,dims))+'.json')
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(dict(passed=True,scheme=scheme_name,built_storage_keys=list(context.cache),dimensions=dims.tolist(),reference='Independent occupied-cell AABB intersections',cases=rows),indent=2))
    print(f'Passed {len(rows)} GPU {scheme_name} cases, {len(origins)} rays each. {out}')


if __name__=='__main__':main()
