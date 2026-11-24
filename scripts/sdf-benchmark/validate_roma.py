"""ROMA GPU rotation versus CPU resampling, traversal versus independent box slabs."""
import json
from pathlib import Path
import numpy as np
import wgpu
from roma import build_roma, compile_roma, select_views, make_views


def box_reference(grid, origins, directions, tmin=0.,tmax=1e30):
    z,y,x=np.nonzero(grid);lower=np.stack([x,y,z],axis=-1).astype(float)
    result=np.full(len(origins),np.inf)
    if not len(lower):return result
    for start in range(0,len(origins),32):
        o=origins[start:start+32,None,:];d=directions[start:start+32,None,:]
        zero=d==0
        aa=np.divide(lower-o,d,out=np.full((len(o),len(lower),3),-np.inf),where=~zero)
        bb=np.divide(lower+1-o,d,out=np.full_like(aa,np.inf),where=~zero)
        near=np.maximum(tmin,np.minimum(aa,bb).max(axis=-1));far=np.minimum(tmax,np.maximum(aa,bb).min(axis=-1))
        valid=(far>near)&np.all(~zero|((o>=lower)&(o<lower+1)),axis=-1)
        result[start:start+32]=np.where(valid,near,np.inf).min(axis=1)
    return result


def main():
    adapter=next(a for a in wgpu.gpu.enumerate_adapters_sync() if '5070' in str(a.info))
    device=adapter.request_device_sync(required_features=['timestamp-query'])
    dims=np.array([9,7,35]);rng=np.random.default_rng(20261125)
    single=np.zeros(tuple(dims[::-1]),np.uint32);single[-1,3,4]=1
    patterns=dict(empty=np.zeros_like(single),solid=np.ones_like(single),single=single,
        sparse=(rng.random(single.shape)<.03).astype(np.uint32))
    origins=rng.uniform(-10,dims+10,(512,3)).astype(np.float32)
    directions=rng.normal(size=origins.shape).astype(np.float32);directions/=np.linalg.norm(directions,axis=1)[:,None]
    # Explicit axis-parallel, +/- zero, origins inside and outside the grid.
    origins=np.concatenate([origins,np.tile([[0,0,0],[4,3,17],[-.5,3,17],[20,3,17]],(6,1))]).astype(np.float32)
    directions=np.concatenate([directions,np.repeat(np.array([[1,0,0],[-1,0,0],[0,1,0],[0,-1,0],[0,0,1],[0,0,-1]],np.float32),4,axis=0)])
    constants=dict(NX=9,NY=7,NZ=35,WIDTH=8,HEIGHT=8,RAY_COUNT=len(origins),CELL='1.0',LO='0.0,0.0,0.0')
    inputs=np.zeros((len(origins),2,4),np.float32);inputs[:,0,:3]=origins;inputs[:,1,:3]=directions
    rays=device.create_buffer_with_data(data=inputs,usage=wgpu.BufferUsage.STORAGE)
    rows=[]
    for resolution in (None,32):
        for pattern,base in patterns.items():
            for bitset in (False,True):
                bits=np.pad(base.ravel().astype(np.uint8),(0,(-base.size)%32))
                data=np.packbits(bits,bitorder='little').view(np.uint32) if bitset else base.ravel()
                occ=dict(buffer=device.create_buffer_with_data(data=data,usage=wgpu.BufferUsage.STORAGE),bitset=bitset)
                words=make_views(dims,2,resolution=resolution)[2]
                storage=build_roma(device,occ,dims,constants,angular=2,repeats=1,resolution=resolution,chunk_words=(words+2)//3)
                split=storage['report']['split_words'];words=storage['report']['atlas_bytes']//4
                atlas=np.concatenate([np.frombuffer(device.queue.read_buffer(b),np.uint32).copy() for b in storage['buffers']])[:words]
                grids=[]
                for view in storage['views']:
                    nx,ny,nz=view['dimensions'];wp=(nz+31)//32;offset=view['word_offset']
                    packed=atlas[offset:offset+view['words']].reshape(ny,nx,wp)
                    grid=np.unpackbits(packed.view(np.uint8),bitorder='little',axis=-1)[...,:nz].transpose(2,0,1)
                    z,y,x=np.indices((nz,ny,nx),dtype=np.float32)
                    local=(np.stack([x,y,z],axis=-1)+.5)*np.array(view['scale'],np.float32)+view['lower_cells']
                    basis=np.array([view['right'],view['up'],view['direction']],np.float32)
                    p=np.floor(local@basis+dims*.5).astype(int)
                    valid=np.all((p>=0)&(p<dims),axis=-1);expected=np.zeros_like(grid)
                    q=p[valid];expected[valid]=base[q[:,2],q[:,1],q[:,0]]
                    assert np.array_equal(grid,expected),f'CPU/GPU ROMA generation mismatch: {pattern}, resolution={resolution}'
                    # Tail bits must never manufacture voxels beyond the view.
                    if nz%32:assert np.all(packed[...,-1]>>(nz%32)==0)
                    grids.append(grid)
                selections=select_views(directions,2)
                for snap in (True,False):
                    mode=compile_roma(device,storage,constants,snap,inputs=rays,result_count=len(origins))
                    encoder=device.create_command_encoder();compute=encoder.begin_compute_pass()
                    compute.set_pipeline(mode['pipeline']);compute.set_bind_group(0,mode['group']);compute.dispatch_workgroups((len(origins)+63)//64);compute.end()
                    device.queue.submit([encoder.finish()])
                    actual=np.frombuffer(device.queue.read_buffer(mode['result']),np.float32).reshape(-1,4)
                    expected=np.full(len(origins),np.inf)
                    for index,view in enumerate(storage['views']):
                        selected=selections==index
                        basis=np.array([view['right'],view['up'],view['direction']]);scale=np.array(view['scale'])
                        o=((origins[selected]-(dims-1)*.5)@basis.T-view['lower_cells'])/scale
                        d=directions[selected]@basis.T/scale
                        if snap:
                            sign=np.where(d[:,2]>=0,1.,-1.);d[:]=0;d[:,2]=sign/scale[2]
                        expected[selected]=box_reference(grids[index],o,d)
                    hit=np.isfinite(expected)
                    if not np.array_equal(hit,actual[:,2]>0):
                        bad=np.flatnonzero(hit!=(actual[:,2]>0));raise AssertionError(f'{pattern}, snap={snap}, resolution={resolution}, hit mismatch {bad[:10]}')
                    error=np.abs(expected[hit]-actual[hit,0])
                    assert np.all(error<2e-4),f'ROMA depth mismatch {error.max()}'
                    assert not actual[:,3].any(),'ROMA column traversal exhausted'
                    rows.append(dict(pattern=pattern,bitset=bitset,snap=snap,resolution=resolution,rays=len(origins),max_depth_error=float(error.max()) if len(error) else 0))
                    # Finite any-hit segment: verify both clipping ends and query behavior.
                    mode=compile_roma(device,storage,constants,snap,inputs=rays,result_count=len(origins),any_hit=True,tmin=1.25,tmax=12.5)
                    encoder=device.create_command_encoder();compute=encoder.begin_compute_pass()
                    compute.set_pipeline(mode['pipeline']);compute.set_bind_group(0,mode['group']);compute.dispatch_workgroups((len(origins)+63)//64);compute.end();device.queue.submit([encoder.finish()])
                    actual=np.frombuffer(device.queue.read_buffer(mode['result']),np.float32).reshape(-1,4)
                    expected=np.full(len(origins),np.inf)
                    for index,view in enumerate(storage['views']):
                        selected=selections==index;basis=np.array([view['right'],view['up'],view['direction']]);scale=np.array(view['scale'])
                        o=((origins[selected]-(dims-1)*.5)@basis.T-view['lower_cells'])/scale
                        d=directions[selected]@basis.T/scale
                        if snap:
                            sign=np.where(d[:,2]>=0,1.,-1.);d[:]=0;d[:,2]=sign/scale[2]
                        expected[selected]=box_reference(grids[index],o,d,1.25,12.5)
                    assert np.array_equal(np.isfinite(expected),actual[:,2]>0),'Finite segment any-hit mismatch'
                    assert not actual[:,3].any()
                    rows.append(dict(pattern=pattern,bitset=bitset,snap=snap,resolution=resolution,query='any',tmin=1.25,tmax=12.5,rays=len(origins)))
    out=Path(__file__).resolve().parents[2]/'build/roma-validation/validation.json';out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(dict(passed=True,cases=rows),indent=2));print('PASS',len(rows),'ROMA GPU cases',out)


if __name__=='__main__':main()
