"""Standalone GPU baseline using the same glTF and camera as Sponza.pyscene.

CPU mode samples a mesh-shell field. JFA mode voxelizes and generates the field
on GPU. Alpha textures are not evaluated. This measures geometry only.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import open3d as o3d
import trimesh
import wgpu
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    grid_options=parser.add_mutually_exclusive_group()
    grid_options.add_argument('--resolution', type=int, default=None, help='Legacy longest-axis cell count')
    grid_options.add_argument('--cell-size',type=float,default=None,help='World-space cell size, default 0.2')
    parser.add_argument('--width', type=int, default=1280)
    parser.add_argument('--height', type=int, default=720)
    parser.add_argument('--frames', type=int, default=100)
    parser.add_argument('--generator', choices=('cpu', 'jfa'), default='cpu')
    parser.add_argument('--generation-repeats', type=int, default=10)
    parser.add_argument('--tracer',choices=('conservative','godot'),default=None,
                        help='JFA defaults to godot; CPU defaults to conservative')
    args = parser.parse_args()
    if args.cell_size is None and args.resolution is None: args.cell_size=.2
    if args.cell_size is not None and (not np.isfinite(args.cell_size) or args.cell_size<=0):
        parser.error('Cell size must be finite and positive')
    args.tracer = args.tracer or ('godot' if args.generator == 'jfa' else 'conservative')
    if args.tracer=='godot' and args.generator!='jfa':
        parser.error('The Godot R8 encoding requires --generator jfa')
    godot = args.tracer=='godot'
    if (args.resolution is not None and args.resolution<1) or min(args.width, args.height, args.frames, args.generation_repeats) < 1:
        parser.error('All numeric arguments must be positive')
    folder = 'build/sdf-jfa-godot-benchmark' if godot else ('build/sdf-jfa-benchmark' if args.generator == 'jfa' else 'build/sdf-benchmark')
    out = ROOT / folder / (f'cell-{args.cell_size:g}' if args.cell_size is not None else str(args.resolution))
    out.mkdir(parents=True, exist_ok=True)
    asset = ROOT / 'media/Sponza/Sponza.gltf'
    mesh = trimesh.load_scene(asset, process=False).to_mesh()
    vertices = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.faces, dtype=np.uint32)
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(o3d.core.Tensor(vertices), o3d.core.Tensor(faces))
    cell = args.cell_size if args.cell_size is not None else float(np.ptp(vertices, axis=0).max() / args.resolution)
    lo = vertices.min(axis=0) - 3 * cell
    dims = np.ceil((vertices.max(axis=0) + 3 * cell - lo) / cell).astype(int) + 1
    hi=lo+(dims-1)*cell
    covers=bool(np.all(lo<=vertices.min(axis=0)) and np.all(hi>=vertices.max(axis=0)))
    assert covers,'Distance field must cover the entire scene AABB'
    nx, ny, nz = map(int, dims)
    # A shell wider than the interpolation error keeps thin/open surfaces visible.
    shell = cell * np.sqrt(3)
    key = hashlib.sha256(vertices.tobytes()+faces.tobytes()).hexdigest()
    cache = out / 'field.npy'
    meta_path = out / 'field.json'
    meta = dict(mesh_hash=key, dims=dims.tolist(), cell=cell, shell=shell)
    start = time.perf_counter()
    if args.generator == 'jfa':
        field = None
    elif cache.exists() and meta_path.exists() and json.loads(meta_path.read_text()) == meta:
        field = np.load(cache)
    else:
        field = np.empty((nz, ny, nx), np.float32)
        x, y = np.meshgrid(np.arange(nx), np.arange(ny), indexing='xy')
        for z in range(nz):
            points = np.stack((x, y, np.full_like(x, z)), axis=-1).astype(np.float32)*cell+lo
            field[z] = scene.compute_distance(o3d.core.Tensor(points.astype(np.float32))).numpy()-shell
            if z % 32 == 0:
                print(f'Baking slice {z}/{nz}', flush=True)
        np.save(cache, field)
        meta_path.write_text(json.dumps(meta, indent=2))
    bake_seconds = time.perf_counter()-start
    adapters = wgpu.gpu.enumerate_adapters_sync()
    adapter = next((a for a in adapters if '5070' in str(a.info)), None)
    if adapter is None:
        raise RuntimeError(f'RTX 5070 not found: {[a.info for a in adapters]}')
    field_bytes = int(np.prod(dims))*4
    buffer_size = max(field_bytes, args.width*args.height*16)
    device = adapter.request_device_sync(required_features=['timestamp-query'], required_limits={'max-storage-buffer-binding-size': buffer_size, 'max-buffer-size': buffer_size})
    print(dict(adapter.info), flush=True)
    shader = Path(__file__).with_name('trace_godot.wgsl' if godot else 'trace.wgsl').read_text()
    constants = dict(NX=nx, NY=ny, NZ=nz, WIDTH=args.width, HEIGHT=args.height, CELL=repr(cell), LO=','.join(str(float(v)) for v in lo))
    for k,v in constants.items():
        shader=shader.replace('$'+k,str(v))
    module=device.create_shader_module(code=shader)
    pipeline=device.create_compute_pipeline(layout='auto', compute={'module':module,'entry_point':'main'})
    generation = None
    if args.generator == 'jfa':
        from gpu_generate import generate
        grid, generation = generate(device, vertices, faces, lo, dims, cell, args.generation_repeats,godot=godot)
        shell = None
    else:
        grid=device.create_buffer_with_data(data=field, usage=wgpu.BufferUsage.STORAGE)
    result=device.create_buffer(size=args.width*args.height*16, usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
    if godot:
        sampler=device.create_sampler(min_filter='linear',mag_filter='linear',mipmap_filter='nearest',
            address_mode_u='clamp-to-edge',address_mode_v='clamp-to-edge',address_mode_w='clamp-to-edge')
        entries=[{'binding':0,'resource':grid.create_view()}, {'binding':1,'resource':{'buffer':result}},
                 {'binding':2,'resource':sampler}]
    else:
        entries=[{'binding':i,'resource':{'buffer':b}} for i,b in enumerate((grid,result))]
    bindings=device.create_bind_group(layout=pipeline.get_bind_group_layout(0), entries=entries)
    queries=device.create_query_set(type='timestamp',count=2)
    times=device.create_buffer(size=16,usage=wgpu.BufferUsage.QUERY_RESOLVE|wgpu.BufferUsage.COPY_SRC)
    durations=[]
    for frame in range(args.frames+20):
        encoder=device.create_command_encoder()
        compute=encoder.begin_compute_pass(timestamp_writes={'query_set':queries,'beginning_of_pass_write_index':0,'end_of_pass_write_index':1})
        compute.set_pipeline(pipeline)
        compute.set_bind_group(0,bindings)
        compute.dispatch_workgroups((args.width+7)//8,(args.height+7)//8)
        compute.end()
        encoder.resolve_query_set(queries,0,2,times,0)
        device.queue.submit([encoder.finish()])
        ticks=np.frombuffer(device.queue.read_buffer(times),dtype=np.uint64)
        if frame>=20:
            durations.append(float(int(ticks[1])-int(ticks[0]))/1e6)
    pixels=np.frombuffer(device.queue.read_buffer(result),np.float32).reshape(args.height,args.width,4).copy()
    # Independent triangle depth reference, matching shader pixel centers/FOV.
    forward=np.array([17.,.9,0]); forward/=np.linalg.norm(forward)
    right=np.cross(forward,[0,1,0]); right/=np.linalg.norm(right)
    up=np.cross(right,forward)
    xx,yy=np.meshgrid((np.arange(args.width)+.5)/args.width*2-1,(np.arange(args.height)+.5)/args.height*2-1)
    directions=forward+xx[...,None]*right*(args.width/args.height)*(12/18)-yy[...,None]*up*(12/18)
    directions/=np.linalg.norm(directions,axis=-1,keepdims=True)
    rays=np.concatenate((np.broadcast_to([-9,1.6,0],directions.shape),directions),axis=-1).astype(np.float32)
    reference=scene.cast_rays(o3d.core.Tensor(rays))['t_hit'].numpy()
    hit=pixels[...,2]>0
    refhit=np.isfinite(reference)
    both=hit & refhit
    errors=np.abs(pixels[...,0][both]-reference[both])
    for name,depth,mask in [('depth',pixels[...,0],hit),('reference',reference,refhit)]:
        image=np.where(mask,np.clip(depth/40,0,1),0)
        Image.fromarray((image*255).astype(np.uint8)).save(out/f'{name}.png')
    heat=np.clip(pixels[...,1]/128,0,1)
    Image.fromarray((np.stack((heat,heat*heat,1-heat),axis=-1)*255).astype(np.uint8)).save(out/'steps.png')
    np.save(out/'pixels.npy',pixels)
    report=dict(asset=str(asset),asset_hash=key,adapter=dict(adapter.info),representation='GPU voxel-surface distance field' if generation else 'sampled two-sided mesh-shell SDF; alpha ignored; no RT acceleration',resolution=args.resolution,dimensions=dims.tolist(),field_mib=field_bytes/2**20,cell_world=cell,shell_half_width_world=shell,bake_or_cache_load_seconds=None if generation else bake_seconds,image_size=[args.width,args.height],warmup_frames=20,measured_frames=args.frames,gpu_ms_median=float(np.median(durations)),gpu_ms_p95=float(np.percentile(durations,95)),gpu_ms_samples=durations,steps_mean=float(pixels[...,1].mean()),unconverged_fraction=float(pixels[...,3].mean()),hit_fraction=float(hit.mean()),triangle_hit_fraction=float(refhit.mean()),hit_disagreement_fraction=float((hit!=refhit).mean()),depth_absolute_error_median=float(np.median(errors)) if errors.size else None,depth_absolute_error_p95=float(np.percentile(errors,95)) if errors.size else None)
    if generation:
        report['generation'] = generation
        report['limitations'] = ['Standalone compute experiment, not Godot or Falcor renderer timing', 'Alpha cutouts and material shading omitted', 'Full-scene rebuild, no cascades or scrolling', 'JFA is approximate; sphere tracing has no strict conservative-step guarantee']
    report['tracer'] = args.tracer
    report['sampling'] = 'R8_UNORM 3D texture, hardware trilinear, LOD 0, clamp-to-edge' if godot else 'float32 buffer, manual trilinear'
    report['step_factor'] = 1.0 if godot else 1/np.sqrt(3)
    report['hit_threshold_cells'] = .05
    report['field_mib'] = int(np.prod(dims))*(1 if godot else 4)/2**20
    report.update(grid_classification='world_cell_size' if args.cell_size is not None else 'legacy_longest_axis_cells',
        scene_bounds=[vertices.min(axis=0).tolist(),vertices.max(axis=0).tolist()],
        field_bounds=[lo.tolist(),hi.tolist()],covers_scene_aabb=covers)
    (out/'report.json').write_text(json.dumps(report,indent=2))
    display = {k:v for k,v in report.items() if k!='gpu_ms_samples'}
    if generation:
        display['generation'] = {k:v for k,v in generation.items() if k!='generation_samples'}
    print(json.dumps(display,indent=2),flush=True)


if __name__=='__main__':
    main()
