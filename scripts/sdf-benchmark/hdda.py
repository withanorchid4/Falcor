"""GPU OR hierarchy for NanoVDB-inspired HDDA over the shared dense occupancy."""
import numpy as np
import wgpu


def build_hierarchy(device, occupancy, dims, repeats=10):
    shape=np.array(dims,dtype=np.int64)
    levels=[]; offset=0
    while len(levels)<6 and np.any(shape>1):
        shape=(shape+1)//2
        levels.append((*map(int,shape),offset));offset+=int(np.prod(shape))
    # One level is retained even for a 1x1x1 test grid.
    if not levels: levels=[(1,1,1,0)];offset=1
    buffer=device.create_buffer(size=offset*4,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
    pipelines=[]
    prev=tuple(map(int,dims));prev_offset=0
    for index,(nx,ny,nz,dst) in enumerate(levels):
        px,py,pz=prev
        source=(f'let i=(p.z*{py}u+p.y)*{px}u+p.x; '
                + ('return (base[i/32u]>>(i%32u))&1u;' if occupancy['bitset'] else 'return base[i];')) if index==0 else f'return tree[{prev_offset}u+(p.z*{py}u+p.y)*{px}u+p.x];'
        shader=f"""
@group(0) @binding(0) var<storage,read> base:array<u32>;
@group(0) @binding(1) var<storage,read_write> tree:array<u32>;
fn read_child(p:vec3<u32>)->u32 {{
 if(any(p>=vec3<u32>({px}u,{py}u,{pz}u))) {{return 0u;}}
 {source}
}}
@compute @workgroup_size(256) fn main(@builtin(global_invocation_id) id:vec3<u32>) {{
 let i=id.x+id.y*65535u*256u;if(i>={nx*ny*nz}u) {{return;}}
 let q=vec3<u32>(i%{nx}u,(i/{nx}u)%{ny}u,i/{nx*ny}u)*2u;
 var value=0u;
 for(var z=0u;z<2u;z++) {{for(var y=0u;y<2u;y++) {{for(var x=0u;x<2u;x++) {{
 value|=read_child(q+vec3<u32>(x,y,z));
 }}}}}}
 tree[{dst}u+i]=value;
}}"""
        pipeline=device.create_compute_pipeline(layout='auto',compute={'module':device.create_shader_module(code=shader),'entry_point':'main'})
        entries=[{'binding':1,'resource':{'buffer':buffer}}]
        if index==0: entries.insert(0,{'binding':0,'resource':{'buffer':occupancy['buffer']}})
        group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=entries)
        pipelines.append((pipeline,group,(nx*ny*nz+255)//256))
        prev=(nx,ny,nz);prev_offset=dst
    query=device.create_query_set(type='timestamp',count=2)
    times=device.create_buffer(size=16,usage=wgpu.BufferUsage.QUERY_RESOLVE|wgpu.BufferUsage.COPY_SRC)
    samples=[]
    for frame in range(3+repeats):
        encoder=device.create_command_encoder()
        for index,(pipeline,group,count) in enumerate(pipelines):
            stamps={'query_set':query}
            if index==0: stamps['beginning_of_pass_write_index']=0
            if index==len(pipelines)-1: stamps['end_of_pass_write_index']=1
            compute=encoder.begin_compute_pass(**(dict(timestamp_writes=stamps) if len(stamps)>1 else {}))
            compute.set_pipeline(pipeline);compute.set_bind_group(0,group)
            # Large grids can exceed the maximum one-dimensional dispatch count.
            compute.dispatch_workgroups(min(count,65535),(count+65534)//65535);compute.end()
        encoder.resolve_query_set(query,0,2,times,0);device.queue.submit([encoder.finish()])
        ticks=np.frombuffer(device.queue.read_buffer(times),np.uint64)
        if frame>=3: samples.append(float(int(ticks[1])-int(ticks[0]))/1e6)
    constants={'LEVELS':len(levels),'LEVEL_INFO':','.join('vec4<u32>('+','.join(str(x)+'u' for x in level)+')' for level in levels)}
    report=dict(levels=[list(x) for x in levels],max_block_edge=2**len(levels),bytes=offset*4,
                gpu_ms_median=float(np.median(samples)),gpu_ms_p95=float(np.percentile(samples,95)),gpu_ms_samples=samples,
                method='GPU 2x2x2 OR reduction; up to 64-cell aligned blocks',
                reference='https://github.com/AcademySoftwareFoundation/openvdb/blob/master/nanovdb/nanovdb/math/HDDA.h')
    return buffer,constants,report


GODOT_HDDA_REFERENCE='https://github.com/OrangeeZ/godot-pineapple/blob/da1410fa3516d08cc31b6e86bd6673b9ce776316/servers/rendering/renderer_rd/shaders/environment/hddagi_integrate.glsl'


def build_packed_hierarchy(device, occupancy, dims, repeats=10, full_levels=False):
    """Godot-style 4^3 block masks, bit-packed upper occupancy, no geometry changes.

    Retain a 64-cell skip level for the whole-scene grid. Intermediate 16/32-cell
    bitmaps are construction reductions in compact mode. full_levels preserves
    the original 64/32/16/8/4/2/1 skip topology for a storage-layout control.
    """
    dims=tuple(map(int,dims))
    shapes={edge:tuple((x+edge-1)//edge for x in dims) for edge in (4,8,16,32,64)}
    block_words=int(np.prod(shapes[4]))*2
    offsets={};offset=block_words
    for edge in (8,16,32,64):
        offsets[edge]=offset;offset+=(int(np.prod(shapes[edge]))+31)//32
    buffer=device.create_buffer(size=offset*4,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
    pipelines=[]
    nx,ny,nz=dims;bx,by,bz=shapes[4]
    base_read=('return (base[i/32u]>>(i%32u))&1u;' if occupancy['bitset'] else 'return select(0u,1u,base[i]!=0u);')
    shader=f"""
@group(0) @binding(0) var<storage,read> base:array<u32>;
@group(0) @binding(1) var<storage,read_write> tree:array<u32>;
fn occupied_at(p:vec3<u32>)->u32 {{
 if(any(p>=vec3<u32>({nx}u,{ny}u,{nz}u))) {{return 0u;}}
 let i=(p.z*{ny}u+p.y)*{nx}u+p.x;{base_read}
}}
@compute @workgroup_size(256) fn main(@builtin(global_invocation_id) id:vec3<u32>) {{
 let i=id.x+id.y*65535u*256u;if(i>={bx*by*bz}u) {{return;}}
 let q=vec3<u32>(i%{bx}u,(i/{bx}u)%{by}u,i/{bx*by}u)*4u;
 var mask=vec2<u32>(0);
 for(var z=0u;z<4u;z++) {{for(var y=0u;y<4u;y++) {{for(var x=0u;x<4u;x++) {{
 let bit=z*16u+y*4u+x;
 mask[bit/32u]|=occupied_at(q+vec3<u32>(x,y,z))<<(bit%32u);
 }}}}}}
 tree[i*2u]=mask.x;tree[i*2u+1u]=mask.y;
}}"""
    def add(shader,count,base=False):
        pipeline=device.create_compute_pipeline(layout='auto',compute={'module':device.create_shader_module(code=shader),'entry_point':'main'})
        entries=[{'binding':1,'resource':{'buffer':buffer}}]
        if base: entries.insert(0,{'binding':0,'resource':{'buffer':occupancy['buffer']}})
        group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=entries)
        pipelines.append((pipeline,group,(count+255)//256))
    add(shader,bx*by*bz,True)
    for edge in (8,16,32,64):
        px,py,pz=shapes[edge//2];sx,sy,sz=shapes[edge];dst=offsets[edge]
        source=(f'return tree[i*2u]|tree[i*2u+1u];' if edge==8 else
                f'return (tree[{offsets[edge//2]}u+i/32u]>>(i%32u))&1u;')
        count=sx*sy*sz;words=(count+31)//32
        shader=f"""
@group(0) @binding(1) var<storage,read_write> tree:array<u32>;
fn child_at(p:vec3<u32>)->u32 {{
 if(any(p>=vec3<u32>({px}u,{py}u,{pz}u))) {{return 0u;}}
 let i=(p.z*{py}u+p.y)*{px}u+p.x;{source}
}}
@compute @workgroup_size(256) fn main(@builtin(global_invocation_id) id:vec3<u32>) {{
 let word=id.x+id.y*65535u*256u;if(word>={words}u) {{return;}}
 var bits=0u;
 for(var bit=0u;bit<32u;bit++) {{
 let i=word*32u+bit;if(i>={count}u) {{break;}}
 let q=vec3<u32>(i%{sx}u,(i/{sx}u)%{sy}u,i/{sx*sy}u)*2u;
 var value=0u;
 for(var z=0u;z<2u;z++) {{for(var y=0u;y<2u;y++) {{for(var x=0u;x<2u;x++) {{
 value|=child_at(q+vec3<u32>(x,y,z));
 }}}}}}
 if(value!=0u) {{bits|=1u<<bit;}}
 }}
 tree[{dst}u+word]=bits;
}}"""
        add(shader,words)
    query=device.create_query_set(type='timestamp',count=2)
    times=device.create_buffer(size=16,usage=wgpu.BufferUsage.QUERY_RESOLVE|wgpu.BufferUsage.COPY_SRC)
    samples=[]
    for frame in range(3+repeats):
        encoder=device.create_command_encoder()
        for index,(pipeline,group,count) in enumerate(pipelines):
            stamps={'query_set':query}
            if index==0: stamps['beginning_of_pass_write_index']=0
            if index==len(pipelines)-1: stamps['end_of_pass_write_index']=1
            compute=encoder.begin_compute_pass(**(dict(timestamp_writes=stamps) if len(stamps)>1 else {}))
            compute.set_pipeline(pipeline);compute.set_bind_group(0,group)
            compute.dispatch_workgroups(min(count,65535),(count+65534)//65535);compute.end()
        encoder.resolve_query_set(query,0,2,times,0);device.queue.submit([encoder.finish()])
        ticks=np.frombuffer(device.queue.read_buffer(times),np.uint64)
        if frame>=3: samples.append(float(int(ticks[1])-int(ticks[0]))/1e6)
    constants={}
    for edge in (4,8,16,32,64):
        for axis,value in zip('XYZ',shapes[edge]):constants[f'B{edge}{axis}']=value
    constants.update(R8_OFFSET=offsets[8],R16_OFFSET=offsets[16],R32_OFFSET=offsets[32],R64_OFFSET=offsets[64],FULL_BINARY=str(full_levels).lower())
    report=dict(bytes=offset*4,block_mask_bytes=block_words*4,upper_bitmap_bytes=(offset-block_words)*4,
        shapes={str(k):list(v) for k,v in shapes.items()},word_offsets={str(k):v for k,v in offsets.items()},
        gpu_ms_median=float(np.median(samples)),gpu_ms_p95=float(np.percentile(samples,95)),gpu_ms_samples=samples,
        generation_warmups=3,generation_repeats=repeats,traversal_cell_edges=[64,32,16,8,4,2,1] if full_levels else [64,8,4,1],
        method='Godot-style 4x4x4 occupancy in two uint32 words, register-cached leaf traversal; bit-packed upper levels',
        reference=GODOT_HDDA_REFERENCE)
    return buffer,constants,report
