"""GPU triangle voxelization and full-resolution JFA, without CPU distance queries."""
from pathlib import Path
import time
import re
import numpy as np
import wgpu


def generate(device, vertices, faces, lo, dims, cell, repeats=10, godot=False, force_split=False,
             return_occupancy=False, occupancy_only=False):
    start = time.perf_counter()
    nx, ny, nz = map(int, dims)
    count = nx*ny*nz
    split = force_split or count*4>device.limits['max-storage-buffer-binding-size']
    if split and not godot: raise ValueError('Split seed buffers require the R8 texture profile')
    split_at=(count+1)//2
    tri = (vertices[faces]-lo)/cell
    normal = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
    dominant = np.argmax(np.abs(normal), axis=1)
    # Vectorize descriptor preparation for instanced scenes with millions of
    # triangles. Ordering is identical to the original triangle/y/x loops.
    ids=np.arange(len(tri))
    u=np.where(dominant==0,1,0);v=np.where(dominant==2,1,2)
    low=np.maximum(np.ceil(tri.min(axis=1)-.5).astype(np.int32),0)
    high=np.minimum(np.floor(tri.max(axis=1)+.5).astype(np.int32),dims-1)
    columns=np.maximum(0,(high[ids,u]-low[ids,u])//8+1)
    rows=np.maximum(0,(high[ids,v]-low[ids,v])//8+1)
    counts=columns*rows
    counts[np.abs(normal[ids,dominant])<1e-12]=0
    total=int(counts.sum())
    if not total:
        raise ValueError('No nondegenerate triangles to voxelize')
    repeated=np.repeat(ids,counts)
    offsets=np.arange(total)-np.repeat(np.cumsum(counts)-counts,counts)
    tiles=np.empty((total,4),np.uint32)
    tiles[:,0]=repeated
    tiles[:,1]=low[repeated,u[repeated]]+(offsets%columns[repeated])*8
    tiles[:,2]=low[repeated,v[repeated]]+(offsets//columns[repeated])*8
    tiles[:,3]=dominant[repeated]
    padded = np.zeros((len(faces), 3, 4), np.float32)
    padded[:, :, :3] = tri
    data_usage = wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC
    occupancy_bytes=((count+31)//32)*4 if split else count*4
    occ = device.create_buffer(size=occupancy_bytes, usage=data_usage)
    def seed_buffer():
        if split:
            return [device.create_buffer(size=split_at*4,usage=data_usage),
                    device.create_buffer(size=(count-split_at)*4,usage=data_usage)]
        return device.create_buffer(size=count*4,usage=data_usage)
    seeds = [] if occupancy_only else [seed_buffer() for _ in range(2)]
    row_bytes = ((nx+255)//256)*256
    if occupancy_only:
        grid=None
    elif godot:
        grid = device.create_texture(size=(nx,ny,nz),dimension='3d',format='r8unorm',
            usage=wgpu.TextureUsage.TEXTURE_BINDING|wgpu.TextureUsage.COPY_DST|wgpu.TextureUsage.COPY_SRC)
        packed = device.create_buffer(size=row_bytes*ny*nz,usage=data_usage)
    else:
        grid = device.create_buffer(size=count*4, usage=data_usage)
    triangles = device.create_buffer_with_data(data=padded, usage=wgpu.BufferUsage.STORAGE)
    tile_buffer = device.create_buffer_with_data(data=tiles, usage=wgpu.BufferUsage.STORAGE)
    cpu_prepare_seconds = time.perf_counter()-start
    shader = Path(__file__).with_name('generate.wgsl').read_text()
    if split:
        shader=shader.replace('atomicStore(&occupied[index(p)],0u)','write_occupied(index(p),0u)')
        shader=shader.replace('atomicStore(&occupied[index(vec3<u32>(p))],1u)','write_occupied(index(vec3<u32>(p)),1u)')
        shader=shader.replace('atomicLoad(&occupied[i])','read_occupied(i)')
        shader=shader.replace('source[index(vec3<u32>(q))]','read_seed(index(vec3<u32>(q)))')
        shader=shader.replace('source[i]','read_seed(i)')
        shader=re.sub(r'destination\[i\]=([^;]+);',r'write_seed(i,\1);',shader)
        shader+=Path(__file__).with_name('large_grid.wgsl').read_text().replace('$SEED_SPLIT',str(split_at))
    for k, v in dict(NX=nx, NY=ny, NZ=nz, TILE_COUNT=len(tiles), CELL=repr(cell),ROW_WORDS=row_bytes//4).items():
        shader = shader.replace('$'+k, str(v))
    start = time.perf_counter()
    module = device.create_shader_module(code=shader)
    store_name = 'store_r8' if godot else 'store'
    pipeline_names=('clear','voxelize') if occupancy_only else ('clear', 'voxelize', 'initialize', 'jump', store_name)
    pipelines = {name: device.create_compute_pipeline(layout='auto', compute={'module':module, 'entry_point':name})
                 for name in pipeline_names}

    def bind(name, resources):
        resources=dict(resources)
        for binding,high in ((3,8),(4,9)):
            if binding in resources and isinstance(resources[binding],list):
                buffers=resources.pop(binding);resources[binding]=buffers[0];resources[high]=buffers[1]
        return device.create_bind_group(layout=pipelines[name].get_bind_group_layout(0),
            entries=[{'binding':i, 'resource':{'buffer':b}} for i,b in resources.items()])

    clear = bind('clear', {0:occ})
    voxel = bind('voxelize', {0:occ, 1:triangles, 2:tile_buffer})
    init = None if occupancy_only else bind('initialize', {0:occ, 4:seeds[0]})
    steps = []
    step = 1 << ((max(nx,ny,nz)-1).bit_length()-1)
    while step >= 1:
        steps.append(step)
        step //= 2
    # JFA+1: an extra step-1 propagation reduces JFA nearest-seed errors.
    steps.append(1)
    jump_bindings = []
    for i, step in enumerate([] if occupancy_only else steps):
        params = device.create_buffer_with_data(data=np.array([step,0,0,0],np.uint32), usage=wgpu.BufferUsage.UNIFORM)
        jump_bindings.append(bind('jump', {3:seeds[i%2], 4:seeds[1-i%2], 6:params}))
    final_seeds = None if occupancy_only else seeds[len(steps)%2]
    store = None if occupancy_only else bind(store_name, {3:final_seeds, 7:packed} if godot else {3:final_seeds, 5:grid})
    pipeline_seconds = time.perf_counter()-start
    groups = tuple((int(v)+3)//4 for v in dims)
    stages = [('clear', clear, groups), ('voxelize', voxel, (min(len(tiles),65535),(len(tiles)+65534)//65535,1)),
              ('initialize', init, groups)]
    stages += [('jump', b, groups) for b in jump_bindings]
    store_groups = ((row_bytes//4+3)//4, (ny+3)//4, (nz+3)//4) if godot else groups
    stages += [(store_name, store, store_groups)]
    if occupancy_only: stages=stages[:2]
    query_count = (len(stages)+int(godot and not occupancy_only))*2
    query = device.create_query_set(type='timestamp', count=query_count)
    timing = device.create_buffer(size=query_count*8, usage=wgpu.BufferUsage.QUERY_RESOLVE|wgpu.BufferUsage.COPY_SRC)
    samples = []
    first = None
    for repeat in range(repeats+3):
        wall_start = time.perf_counter()
        encoder = device.create_command_encoder()
        for i, (name, bindings, dispatch) in enumerate(stages):
            compute = encoder.begin_compute_pass(timestamp_writes={'query_set':query,'beginning_of_pass_write_index':i*2,'end_of_pass_write_index':i*2+1})
            compute.set_pipeline(pipelines[name])
            compute.set_bind_group(0, bindings)
            compute.dispatch_workgroups(*dispatch)
            compute.end()
        if godot and not occupancy_only:
            encoder.copy_buffer_to_texture({'buffer':packed,'bytes_per_row':row_bytes,'rows_per_image':ny},
                {'texture':grid},(nx,ny,nz))
            marker=encoder.begin_compute_pass(timestamp_writes={'query_set':query,
                'beginning_of_pass_write_index':len(stages)*2,'end_of_pass_write_index':len(stages)*2+1})
            marker.end()
        encoder.resolve_query_set(query,0,query_count,timing,0)
        device.queue.submit([encoder.finish()])
        ticks = np.frombuffer(device.queue.read_buffer(timing),np.uint64).reshape(-1,2)
        dt = (ticks[:,1]-ticks[:,0]).astype(np.float64)/1e6
        row = dict(clear_ms=float(dt[0]), voxelize_ms=float(dt[1]),
                   voxelization_total_gpu_ms=float((int(ticks[1,1])-int(ticks[0,0]))/1e6),
                   total_gpu_ms=float((int(ticks[-1,1])-int(ticks[0,0]))/1e6),
                   submit_and_readback_wall_ms=(time.perf_counter()-wall_start)*1000)
        if not occupancy_only:
            row.update(initialize_ms=float(dt[2]),jfa_ms=float(dt[3:len(stages)-1].sum()),store_ms=float(dt[len(stages)-1]))
        if godot and not occupancy_only:
            row['texture_copy_and_transition_ms'] = float((int(ticks[-1,1])-int(ticks[-2,1]))/1e6)
        if repeat==0:
            first = row
        if repeat>=3:
            samples.append(row)
    # Onetime diagnostic readbacks, excluded from all timing samples.
    occupancy = np.frombuffer(device.queue.read_buffer(occ),np.uint32).copy()
    occupancy_info=dict(buffer=occ,bitset=split,bytes=occupancy_bytes)
    if split:
        occupancy=np.unpackbits(occupancy.view(np.uint8),bitorder='little',count=count)
    if occupancy_only:
        checks=validate_occupancy(tri,occupancy,dims,np.random.default_rng(20261124))
        checks['occupied_voxels']=int(np.count_nonzero(occupancy))
        summary={k:dict(median=float(np.median([s[k] for s in samples])),p95=float(np.percentile([s[k] for s in samples],95))) for k in samples[0]}
        report=dict(method='Shared GPU triangle-box SAT voxelization only; no JFA',cpu_prepare_and_upload_seconds=cpu_prepare_seconds,
            pipeline_creation_seconds=pipeline_seconds,triangles=len(faces),voxel_tiles=len(tiles),jfa_steps=[],
            occupancy_storage='bitset' if split else 'uint32',occupancy_bytes=occupancy_bytes,generation_warmups=3,
            generation_repeats=repeats,first_generation=first,generation_timings=summary,generation_samples=samples,validation=checks)
        return (None,report,occupancy_info) if return_occupancy else (None,report)
    if split:
        propagated=np.concatenate([np.frombuffer(device.queue.read_buffer(b),np.uint32).copy() for b in final_seeds])
    else:
        propagated = np.frombuffer(device.queue.read_buffer(final_seeds),np.uint32).copy()
    occupied_ids = np.flatnonzero(occupancy)
    valid = propagated != 0xffffffff
    valid_ids = propagated[valid]
    checks = dict(occupied_voxels=int(len(occupied_ids)), invalid_seed_voxels=int((~valid).sum()),
                  seeds_point_to_occupied=bool(np.all(occupancy[valid_ids]!=0)),
                  occupied_seeds_preserved=bool(np.array_equal(propagated[occupied_ids],occupied_ids)))
    if not checks['seeds_point_to_occupied'] or not checks['occupied_seeds_preserved'] or checks['invalid_seed_voxels']:
        raise AssertionError(checks)
    # Exact CPU nearest occupied-center reference for randomly sampled cells.
    import open3d as o3d
    def coords(ids):
        return np.stack((ids%nx,(ids//nx)%ny,ids//(nx*ny)),axis=-1).astype(np.float32)
    nns = o3d.core.nns.NearestNeighborSearch(o3d.core.Tensor(coords(occupied_ids)))
    nns.knn_index()
    rng = np.random.default_rng(20261124)
    query_ids = rng.integers(0,count,size=4096)
    positions = coords(query_ids)
    _, dist2 = nns.knn_search(o3d.core.Tensor(positions),1)
    exact = np.sqrt(dist2.numpy().ravel())
    actual = np.linalg.norm(coords(propagated[query_ids])-positions,axis=1)
    delta = actual-exact
    checks.update(nearest_seed_validation_samples=4096, nearest_seed_error_max_cells=float(delta.max()),
                  nearest_seed_error_mean_cells=float(delta.mean()), nearest_seed_error_over_001_fraction=float((delta>.01).mean()))
    checks.update(validate_occupancy(tri,occupancy,dims,rng))
    if godot:
        checks.update(validate_texture(device,grid,propagated,dims,row_bytes,query_ids))
    summary = {k:dict(median=float(np.median([s[k] for s in samples])),p95=float(np.percentile([s[k] for s in samples],95))) for k in samples[0]}
    print({'generation':summary, 'validation':checks},flush=True)
    report=dict(method='GPU triangle-box SAT voxelization + full-resolution JFA+1',
                      cpu_prepare_and_upload_seconds=cpu_prepare_seconds, pipeline_creation_seconds=pipeline_seconds,
                      triangles=len(faces), voxel_tiles=len(tiles), jfa_steps=steps,
                      field_encoding='R8_UNORM: occupied=0, empty=quantize(1+nearest_seed_distance)' if godot else 'float32 world distance minus half voxel diagonal',
                      split_seed_buffers=split,occupancy_storage='bitset' if split else 'uint32',
                      temporary_and_field_mib=(count*9+occupancy_bytes+row_bytes*ny*nz if godot else count*16)/2**20,
                      generation_warmups=3, generation_repeats=repeats, first_generation=first,
                      generation_timings=summary, generation_samples=samples, validation=checks)
    return (grid,report,occupancy_info) if return_occupancy else (grid,report)


def validate_occupancy(tri,occupancy,dims,rng):
    """Same independent triangle-surface coverage check for SDF and DDA builds."""
    nx,ny,_=map(int,dims)
    selected=rng.integers(0,len(tri),size=16384)
    uv=rng.random((len(selected),2));uv[uv.sum(axis=1)>1]=1-uv[uv.sum(axis=1)>1]
    sample_tri=tri[selected]
    points=sample_tri[:,0]+uv[:,0,None]*(sample_tri[:,1]-sample_tri[:,0])+uv[:,1,None]*(sample_tri[:,2]-sample_tri[:,0])
    cells=np.floor(points+.5).astype(np.int64)
    ids=(cells[:,2]*ny+cells[:,1])*nx+cells[:,0]
    checks=dict(triangle_surface_sample_count=len(ids),triangle_surface_sample_coverage=float((occupancy[ids]!=0).mean()))
    if checks['triangle_surface_sample_coverage']<.999: raise AssertionError(checks)
    return checks


def validate_texture(device, texture, seeds, dims, row_bytes, sample_ids):
    """Check packed GPU output and actual hardware filtering against CPU reference."""
    nx,ny,nz=map(int,dims)
    raw=np.frombuffer(device.queue.read_texture({'texture':texture},
        {'bytes_per_row':row_bytes,'rows_per_image':ny},(nx,ny,nz)),np.uint8)
    raw=raw.reshape(nz,ny,row_bytes)[:,:,:nx]
    q=np.stack((sample_ids%nx,(sample_ids//nx)%ny,sample_ids//(nx*ny)),axis=-1)
    s=seeds[sample_ids]
    xyz=np.stack((s%nx,(s//nx)%ny,s//(nx*ny)),axis=-1)
    expected=np.where(s==sample_ids,0,np.floor(np.minimum(255,1+np.linalg.norm(xyz-q,axis=1))+.5)).astype(np.uint8)
    if not np.array_equal(raw[q[:,2],q[:,1],q[:,0]],expected):
        raise AssertionError('R8 texture encoding mismatch')
    rng=np.random.default_rng(47)
    positions=rng.random((512,3))*(np.array(dims)-2)
    points=np.zeros((512,4),np.float32);points[:,:3]=positions
    module=device.create_shader_module(code='''
@group(0) @binding(0) var tex:texture_3d<f32>;
@group(0) @binding(1) var linear_sampler:sampler;
@group(0) @binding(2) var<storage,read> points:array<vec4<f32>>;
@group(0) @binding(3) var<storage,read_write> values:array<f32>;
@compute @workgroup_size(64) fn main(@builtin(global_invocation_id) i:vec3<u32>) {
values[i.x]=textureSampleLevel(tex,linear_sampler,(points[i.x].xyz+0.5)/vec3<f32>(textureDimensions(tex)),0.0).r;
}''')
    pipeline=device.create_compute_pipeline(layout='auto',compute={'module':module,'entry_point':'main'})
    sampler=device.create_sampler(min_filter='linear',mag_filter='linear',mipmap_filter='nearest')
    point_buffer=device.create_buffer_with_data(data=points,usage=wgpu.BufferUsage.STORAGE)
    result=device.create_buffer(size=512*4,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
    bindings=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[
        {'binding':0,'resource':texture.create_view()}, {'binding':1,'resource':sampler},
        {'binding':2,'resource':{'buffer':point_buffer}}, {'binding':3,'resource':{'buffer':result}}])
    encoder=device.create_command_encoder();compute=encoder.begin_compute_pass()
    compute.set_pipeline(pipeline);compute.set_bind_group(0,bindings);compute.dispatch_workgroups(8);compute.end()
    device.queue.submit([encoder.finish()])
    actual=np.frombuffer(device.queue.read_buffer(result),np.float32)*255
    positions=points[:,:3].astype(np.float64)
    base=np.floor(positions).astype(int);frac=positions-base
    expected=np.zeros(512)
    for z in (0,1):
        for y in (0,1):
            for x in (0,1):
                offset=np.array([x,y,z]);p=base+offset
                weight=np.prod(np.where(offset,frac,1-frac),axis=1)
                expected+=raw[p[:,2],p[:,1],p[:,0]]*weight
    error=float(np.max(np.abs(actual-expected)))
    if error>.1:
        raise AssertionError(f'Hardware trilinear error exceeds 0.1 encoded cell: {error}')
    return dict(r8_encoding_samples=len(sample_ids),r8_encoding_matches=True,
                hardware_trilinear_samples=512,hardware_trilinear_max_error_cells=error)
