"""Check GPU DDA against independent ray/occupied-box intersections, not a CPU DDA."""
import json
from pathlib import Path
import numpy as np
import wgpu
from compare_enhanced import specialize_shader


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
    adapter=next(x for x in wgpu.gpu.enumerate_adapters_sync() if '5070' in str(x.info))
    device=adapter.request_device_sync()
    dims=np.array([7,5,6]);nx,ny,nz=map(int,dims)
    lo=np.zeros(3);cell=1.0
    rng=np.random.default_rng(20261124)
    origins=rng.uniform(-3,9,(4096,3));directions=rng.normal(size=(4096,3))
    origins=np.concatenate((origins,[[0,0,0],[.5,.5,.5],[6.5,2,3],[-.5,2,3],[-1,-1,-1],[10,10,10]]*8))
    explicit=np.array([[1,0,0],[-1,0,0],[0,1,0],[0,0,-1],[1,1,1],[-1,-1,-1],[1,1,0],[0,1,1]],float)
    directions=np.concatenate((directions,np.repeat(explicit,6,axis=0)))
    directions/=np.linalg.norm(directions,axis=1,keepdims=True)
    origins=origins.astype(np.float32);directions=directions.astype(np.float32)
    # Keep explicit ties in binary-exact unit grid coordinates; include -0.
    directions[-1,0]=-0.0
    rays=np.zeros((len(origins),2,4),np.float32);rays[:,0,:3]=origins;rays[:,1,:3]=directions
    sparse=(rng.random((nz,ny,nx))<.2).astype(np.uint32)
    single=np.zeros_like(sparse);single[2,2,3]=1
    cases={'empty':np.zeros_like(sparse),'solid':np.ones_like(sparse),'single':single,'random':sparse}
    shader_path=Path(__file__).with_name('trace_dda.wgsl')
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
            module=device.create_shader_module(code=specialize_shader(shader_path.read_text(),constants))
            pipeline=device.create_compute_pipeline(layout='auto',compute={'module':module,'entry_point':'test_main'})
            occ=device.create_buffer_with_data(data=data,usage=wgpu.BufferUsage.STORAGE)
            inputs=device.create_buffer_with_data(data=rays,usage=wgpu.BufferUsage.STORAGE)
            result=device.create_buffer(size=len(origins)*16,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
            group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[
                {'binding':0,'resource':{'buffer':occ}}, {'binding':1,'resource':{'buffer':result}}, {'binding':2,'resource':{'buffer':inputs}}])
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
    out=Path(__file__).resolve().parents[2]/'build/dda-comparison/validation.json'
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(dict(passed=True,reference='Independent occupied-cell AABB intersections',cases=rows),indent=2))
    print(f'Passed {len(rows)} GPU DDA cases, {len(origins)} rays each. {out}')


if __name__=='__main__':main()
