"""Independent implementation of ROMA (Zeng et al., EGSR 2023), Algorithms 1/2.

No author code was found; no external implementation is copied. Reuses our SAT
base occupancy instead of the paper's three rasterization passes. Rotated grids
retain world-space cell size and cover the entire base voxel-box AABB.
"""
from pathlib import Path
import numpy as np
import wgpu
from shader_utils import specialize_shader

REFERENCE = 'https://zheng95z.github.io/publications/roma23'
SHADER = Path(__file__).with_name('trace_roma.wgsl')


def select_views(directions, angular):
    d=np.asarray(directions,dtype=np.float64)
    d=np.where((d[...,1]<0)[...,None],-d,d)
    disk=d[...,[0,2]]/np.sqrt(1+d[...,1,None])
    r=np.linalg.norm(disk,axis=-1);phi=np.arctan2(disk[...,1],disk[...,0]);q=np.pi/4
    a=np.zeros_like(r);b=np.zeros_like(r)
    one=np.abs(phi)<=q;two=(phi>q)&(phi<3*q);three=np.abs(phi)>=3*q;four=~(one|two|three)
    a[one]=r[one];b[one]=phi[one]*r[one]/q
    b[two]=r[two];a[two]=(2*q-phi[two])*r[two]/q
    a[three]=-r[three];b[three]=(phi[three]-np.where(phi[three]>0,4*q,-4*q))*a[three]/q
    b[four]=-r[four];a[four]=(-2*q-phi[four])*b[four]/q
    xy=np.clip(np.floor((np.stack([a,b],axis=-1)+1)*.5*angular).astype(int),0,angular-1)
    return xy[...,1]*angular+xy[...,0]


def make_views(dims, angular=4, seed=2023, resolution=None):
    if angular < 1 or angular > 16:
        raise ValueError('ROMA angular grid must be in [1,16]')
    rng = np.random.default_rng(seed)
    corners = np.array(np.meshgrid(*[[-x/2,x/2] for x in dims], indexing='ij')).reshape(3,-1).T
    records = np.zeros((angular*angular,80), np.uint8)
    descriptions = []; offset = 0
    for y in range(angular):
        for x in range(angular):
            a,b = (np.array([x,y])+rng.random(2))/angular*2-1
            if abs(a)>abs(b): radius=a; phi=np.pi/4*b/a
            elif b!=0: radius=b; phi=np.pi/2-np.pi/4*a/b
            else: radius=0.; phi=0.
            dx,dy=radius*np.cos(phi),radius*np.sin(phi)
            forward=np.array([dx*np.sqrt(2-radius*radius),1-radius*radius,dy*np.sqrt(2-radius*radius)])
            forward=forward.astype(np.float32);forward/=np.linalg.norm(forward)
            axis=np.array([0.,1.,0.]) if abs(forward[1])<.99 else np.array([1.,0.,0.])
            right=np.cross(axis,forward);right=(right/np.linalg.norm(right)).astype(np.float32)
            up=np.cross(forward,right).astype(np.float32)
            basis=np.array([right,up,forward])
            projected=corners@basis.T
            lo=np.floor(projected.min(axis=0)).astype(np.float32)-1
            shape=(np.ceil(projected.max(axis=0))-lo+1).astype(np.uint32)
            scale=np.ones(3,np.float32)
            if resolution is not None:
                if resolution < 1: raise ValueError('ROMA resolution must be positive')
                scale=shape.astype(np.float32)/resolution
                shape=np.full(3,resolution,np.uint32)
            words=int(shape[0])*int(shape[1])*((int(shape[2])+31)//32)
            index=y*angular+x;record=records[index]
            floats=record[:64].view(np.float32).reshape(4,4)
            floats[0,:3]=right;floats[1,:3]=up;floats[2,:3]=forward;floats[3,:3]=lo
            if offset+words>=2**32: raise ValueError('ROMA atlas exceeds 32-bit addressing')
            floats[:3,3]=scale
            record[64:].view(np.uint32)[:]=[*shape,offset]
            descriptions.append(dict(direction=forward.tolist(),right=right.tolist(),up=up.tolist(),
                lower_cells=lo.tolist(),scale=scale.tolist(),dimensions=shape.tolist(),word_offset=offset,words=words))
            offset+=words
    if offset>=2**32: raise ValueError('ROMA atlas exceeds 32-bit addressing')
    return records, descriptions, offset


def build_roma(device, occupancy, dims, constants, angular=4, seed=2023, repeats=3, budget_mib=6144, resolution=None, chunk_words=None):
    records,views,words=make_views(dims,angular,seed,resolution)
    if words*4>budget_mib*2**20:
        raise ValueError(f'ROMA atlas needs {words*4/2**20:.1f} MiB, budget {budget_mib} MiB; increase cell size or reduce directions')
    limit=min(device.limits['max-storage-buffer-binding-size'],device.limits['max-buffer-size'])//4
    if chunk_words is not None:limit=min(limit,chunk_words)
    split=min(words,limit)
    if words>3*split: raise ValueError('ROMA exceeds three storage binding limits')
    usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC
    buffers=[device.create_buffer(size=max(1,min(split,words-i*split))*4,usage=usage) for i in range(3)]
    metadata=device.create_buffer_with_data(data=records,usage=wgpu.BufferUsage.STORAGE)
    params=dict(constants, BITSET=str(occupancy['bitset']).lower(), ROMA_ANGULAR=angular,
                ROMA_SPLIT=split, ROMA_SEED=seed, ROMA_SNAP='true',ROMA_ANY_HIT='false',ROMA_TMIN='0.0',ROMA_TMAX='1e30')
    code=specialize_shader(SHADER.read_text(),params)
    module=device.create_shader_module(code=code)
    pipeline=device.create_compute_pipeline(layout='auto',compute={'module':module,'entry_point':'generate'})
    group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[
        {'binding':0,'resource':{'buffer':occupancy['buffer']}},
        {'binding':3,'resource':{'buffer':buffers[0]}}, {'binding':4,'resource':{'buffer':buffers[1]}},
        {'binding':6,'resource':{'buffer':buffers[2]}},
        {'binding':5,'resource':{'buffer':metadata}}])
    query=device.create_query_set(type='timestamp',count=2)
    timing=device.create_buffer(size=16,usage=wgpu.BufferUsage.QUERY_RESOLVE|wgpu.BufferUsage.COPY_SRC)
    groups=(max(v['words'] for v in views)+255)//256;samples=[]
    for frame in range(3+repeats):
        encoder=device.create_command_encoder()
        compute=encoder.begin_compute_pass(timestamp_writes={'query_set':query,'beginning_of_pass_write_index':0,'end_of_pass_write_index':1})
        compute.set_pipeline(pipeline);compute.set_bind_group(0,group)
        compute.dispatch_workgroups(min(groups,65535),(groups+65534)//65535,len(views));compute.end()
        encoder.resolve_query_set(query,0,2,timing,0);device.queue.submit([encoder.finish()])
        ticks=np.frombuffer(device.queue.read_buffer(timing),np.uint64)
        if frame>=3: samples.append((int(ticks[1])-int(ticks[0]))/1e6)
    return dict(buffers=buffers,metadata=metadata,constants=params,views=views,records=records,
        report=dict(method='ROMA: nearest-occupancy resampling into ray-aligned bit columns',reference=REFERENCE,
            provenance='Original paper-based reproduction; no public source implementation located',
            angular_grid=angular,directions=len(views),seed=seed,rotated_resolution=resolution,bytes=words*4+records.nbytes,
            atlas_bytes=words*4,split_words=split,views=views,
            gpu_ms_median=float(np.median(samples)),gpu_ms_p95=float(np.percentile(samples,95)),gpu_ms_samples=samples,
            generation_warmups=3,generation_repeats=repeats,
            limitations=['Base occupancy is existing GPU SAT voxelization, not author raster/ROV generation',
                'No temporal jitter/denoiser or radiance/RSM integration; deterministic single-frame traversal test',
                'Each rotated view covers full base AABB; fixed cell size unless rotated_resolution is set',
                'Column depths may exceed 32: scans multiple words, not resolution-independent O(1)']))


def compile_roma(device, storage, constants, snap, *, inputs=None, result_count=None, any_hit=False, tmin=0., tmax=1e30):
    params=dict(storage['constants'])
    params.update(constants);params['ROMA_SNAP']=str(snap).lower()
    params.update(ROMA_ANY_HIT=str(any_hit).lower(),ROMA_TMIN=repr(float(tmin)),ROMA_TMAX=repr(float(tmax)))
    code=SHADER.read_text()
    # Query pipelines bind read-only SRVs; generation keeps writable buffers.
    begin=code.index('fn write_word');end=code.index('fn base_value',begin);code=code[:begin]+code[end:]
    begin=code.index('@compute @workgroup_size(256)');end=code.index('// Inverse',begin);code=code[:begin]+code[end:]
    code=code.replace('var<storage,read_write> atlas','var<storage,read> atlas')
    module=device.create_shader_module(code=specialize_shader(code,params))
    entry='main' if inputs is None else 'test_main'
    pipeline=device.create_compute_pipeline(layout='auto',compute={'module':module,'entry_point':entry})
    count=constants['WIDTH']*constants['HEIGHT'] if result_count is None else result_count
    result=device.create_buffer(size=count*16,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
    entries=[{'binding':1,'resource':{'buffer':result}},
        {'binding':3,'resource':{'buffer':storage['buffers'][0]}},
        {'binding':4,'resource':{'buffer':storage['buffers'][1]}},
        {'binding':6,'resource':{'buffer':storage['buffers'][2]}},
        {'binding':5,'resource':{'buffer':storage['metadata']}}]
    if inputs is not None: entries.append({'binding':2,'resource':{'buffer':inputs}})
    group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=entries)
    return dict(name=('roma-snap' if snap else 'roma-nosnap')+('-any' if any_hit else ''),pipeline=pipeline,
                result=result,group=group,times=[],omega=None,snap=snap,any_hit=any_hit)


def evaluate_quality(device,storage,context,constants,rays,max_samples=16384):
    """Untimed sampled comparison isolates direction snapping from rotation error."""
    from traversal_schemes import SCHEMES
    from traversal_schemes.common import compile_scheme
    indices=np.linspace(0,len(rays)-1,min(max_samples,len(rays)),dtype=int)
    original=rays[indices].copy();directions=original[:,1,:3]
    chosen=select_views(directions,storage['report']['angular_grid'])
    candidates=np.asarray([v['direction'] for v in storage['views']],np.float32)[chosen]
    candidates*=np.where(np.sum(candidates*directions,axis=1)>=0,1.,-1.)[:,None]
    snapped=original.copy();snapped[:,1,:3]=candidates
    results={};params=dict(constants,RAY_COUNT=len(indices))
    for label,data,is_roma,snap in [('base-original',original,False,False),('base-snapped',snapped,False,False),
                                   ('roma-snap',original,True,True),('roma-nosnap',original,True,False)]:
        buffer=device.create_buffer_with_data(data=data,usage=wgpu.BufferUsage.STORAGE)
        mode=compile_roma(device,storage,params,snap,inputs=buffer,result_count=len(indices)) if is_roma else compile_scheme(
            context,SCHEMES['dda'],dict(params,ABSOLUTE_TIMES='true'),entry_point='test_main',inputs=buffer,result_count=len(indices))
        encoder=device.create_command_encoder();compute=encoder.begin_compute_pass()
        compute.set_pipeline(mode['pipeline']);compute.set_bind_group(0,mode['group']);compute.dispatch_workgroups((len(indices)+63)//64);compute.end();device.queue.submit([encoder.finish()])
        results[label]=np.frombuffer(device.queue.read_buffer(mode['result']),np.float32).reshape(-1,4).copy()
    def compare(a,b):
        ah=a[:,2]>0;bh=b[:,2]>0;shared=ah&bh;delta=np.abs(a[shared,0]-b[shared,0])
        return dict(hit_mismatch_count=int(np.count_nonzero(ah!=bh)),hit_mismatch_fraction=float(np.mean(ah!=bh)),
            shared_hit_rays=int(shared.sum()),depth_delta_median=float(np.median(delta)) if len(delta) else None,
            depth_delta_p95=float(np.percentile(delta,95)) if len(delta) else None,
            depth_delta_max=float(delta.max()) if len(delta) else None,
            depth_delta_over_base_cell_fraction=float(np.mean(delta>float(constants['CELL']))) if len(delta) else None)
    angles=np.degrees(np.arccos(np.clip(np.sum(directions*candidates,axis=1),-1,1)))
    return dict(samples=len(indices),sampling='Evenly spaced ray indices; untimed GPU absolute-DDA controls',
        direction_angle_degrees=dict(median=float(np.median(angles)),p95=float(np.percentile(angles,95)),max=float(angles.max())),
        direction_only=compare(results['base-snapped'],results['base-original']),
        rotated_field_snap=compare(results['roma-snap'],results['base-snapped']),
        rotated_field_nosnap=compare(results['roma-nosnap'],results['base-original']))
