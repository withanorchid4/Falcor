"""Benchmark independent DDA/HDDA peers on one shared GPU voxelization."""
import argparse
import json
from pathlib import Path
import numpy as np
import wgpu
from gpu_generate import generate
from scene_inputs import load_scene
from traversal_schemes import SCHEMES, prepare_schemes
from traversal_schemes.common import compile_scheme

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scheme', nargs='+', choices=['all', *SCHEMES], default=['all'])
    parser.add_argument('--list-schemes', action='store_true')
    parser.add_argument('--scene', choices=['sponza', 'emerald-square'], default='sponza')
    parser.add_argument('--cell-size', type=float, default=.2)
    parser.add_argument('--padding-cells', type=int, default=3)
    parser.add_argument('--width', type=int, default=1920)
    parser.add_argument('--height', type=int, default=1080)
    parser.add_argument('--frames', type=int, default=100)
    parser.add_argument('--warmup', type=int, default=20)
    parser.add_argument('--build-repeats', type=int, default=10)
    parser.add_argument('--adapter', default='5070')
    parser.add_argument('--occupancy-bitset', '--force-split', dest='force_split', action='store_true')
    parser.add_argument('--packed-full-levels', action='store_true')
    parser.add_argument('--with-sdf', action='store_true', help='Also generate JFA/R8 and compare SDF + omega-1.2 SDF')
    parser.add_argument('--sdf-omegas', nargs='+', type=float, default=[1., 1.2],
                        help='Fixed-threshold SDF relaxation factors (requires --with-sdf)')
    parser.add_argument('--validate', action='store_true', help='Run an untimed absolute-boundary DDA control')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--roma', choices=['snap', 'nosnap', 'both'], help='Add independent paper-based ROMA modes')
    parser.add_argument('--roma-only', action='store_true', help='Omit timed DDA/HDDA peers; requires --roma')
    parser.add_argument('--roma-angular', type=int, default=4, help='ROMA candidate directions per hemisphere = N*N')
    parser.add_argument('--roma-seed', type=int, default=2023)
    parser.add_argument('--roma-build-repeats', type=int, default=3)
    parser.add_argument('--roma-resolution', type=int, help='Fixed rotated grid resolution per axis; otherwise retain cell size')
    parser.add_argument('--roma-query', choices=['closest','any','both'], default='closest')
    parser.add_argument('--cube-resolution', type=int, help='Paper-scale cubic base grid, overrides --cell-size')
    parser.add_argument('--ray-workload', choices=['camera','diffuse'], default='camera')
    args = parser.parse_args()
    if args.list_schemes:
        print(json.dumps([scheme.describe() for scheme in SCHEMES.values()], ensure_ascii=False, indent=2))
        return
    if 'all' in args.scheme and len(args.scheme) != 1:
        parser.error('Use all alone, or list individual schemes')
    names = list(SCHEMES) if args.scheme == ['all'] else args.scheme
    if args.roma_only:
        if not args.roma:parser.error('--roma-only requires --roma')
        names=[]
    if len(names) != len(set(names)):
        parser.error('Duplicate schemes')
    if not np.isfinite(args.cell_size) or args.cell_size <= 0:
        parser.error('Cell size must be finite and positive')
    if min(args.padding_cells, args.width, args.height, args.frames, args.warmup, args.build_repeats) < 1:
        parser.error('Grid padding, image dimensions and iteration counts must be positive')
    if args.packed_full_levels and 'hdda-packed' not in names:
        parser.error('--packed-full-levels applies only to hdda-packed')
    if any(not np.isfinite(x) or x < 1 or x >= 2 for x in args.sdf_omegas):
        parser.error('SDF relaxation factors must be finite and in [1, 2)')
    if len(set(args.sdf_omegas)) != len(args.sdf_omegas):
        parser.error('Duplicate SDF relaxation factors')
    if args.roma and (not 1<=args.roma_angular<=16 or args.roma_build_repeats<1 or
                     (args.roma_resolution is not None and args.roma_resolution<1)):
        parser.error('ROMA needs angular grid in [1,16], positive resolution and build count')

    vertices, faces, asset, camera, loading = load_scene(args.scene)
    cell = args.cell_size
    lo = vertices.min(axis=0) - args.padding_cells * cell
    dims = np.ceil((vertices.max(axis=0) + args.padding_cells * cell - lo) / cell).astype(int) + 1
    if args.cube_resolution is not None:
        if args.cube_resolution<=2*args.padding_cells+1: parser.error('Cube resolution must exceed grid padding')
        cell=float(np.ptp(vertices,axis=0).max()/(args.cube_resolution-2*args.padding_cells-1))
        lo=vertices.min(axis=0)-args.padding_cells*cell
        dims=np.full(3,args.cube_resolution,dtype=int)
    hi = lo + (dims - 1) * cell
    if int(np.prod(dims)) >= 2**32:
        raise ValueError('Grid exceeds current 32-bit indexing')
    assert np.all(lo <= vertices.min(axis=0)) and np.all(hi >= vertices.max(axis=0))
    adapters = [adapter for adapter in wgpu.gpu.enumerate_adapters_sync() if args.adapter in str(adapter.info)]
    if not adapters:
        raise ValueError(f'No GPU adapter matching {args.adapter!r}')
    adapter = adapters[0]
    ray_bytes=32 if args.ray_workload=='diffuse' else 16
    size = min(max(int(np.prod(dims))*4, args.width*args.height*ray_bytes, len(faces)*48), adapter.limits['max-storage-buffer-binding-size'])
    if args.roma:
        from roma import make_views
        atlas_bytes=make_views(dims,args.roma_angular,args.roma_seed,args.roma_resolution)[2]*4
        if atlas_bytes>6144*2**20:parser.error(f'ROMA requires {atlas_bytes/2**20:.1f} MiB; use fewer directions or --roma-resolution')
        size=max(size,min(atlas_bytes,adapter.limits['max-storage-buffer-binding-size']))
        if atlas_bytes>3*size:parser.error('ROMA exceeds three storage binding limits')
    device = adapter.request_device_sync(required_features=['timestamp-query'], required_limits={
        'max-buffer-size': size, 'max-storage-buffer-binding-size': size})
    texture, generation, occupancy = generate(device, vertices, faces, lo, dims, cell, repeats=3,
        godot=True, force_split=args.force_split, return_occupancy=True, occupancy_only=not args.with_sdf)
    constants = dict(NX=int(dims[0]), NY=int(dims[1]), NZ=int(dims[2]), WIDTH=args.width,
        HEIGHT=args.height, RAY_COUNT=0, CELL=repr(cell), LO=','.join(str(float(x)) for x in lo))
    if args.scene != 'sponza':
        constants.update(CAMERA_POSITION=','.join(str(x) for x in camera['position']),
            CAMERA_FORWARD=','.join(str(float(x)) for x in np.array(camera['target'])-camera['position']),
            CAMERA_UP=','.join(str(x) for x in camera['up']), TAN_HALF_FOV=str(camera['frameHeight']/(2*camera['focalLength'])))
    ray_buffer=None;workload=dict(method='Camera primary rays',rays=args.width*args.height)
    if args.ray_workload=='diffuse':
        from traversal_schemes.common import BuildContext
        from ray_workloads import diffuse_rays
        primary=compile_scheme(BuildContext(device,occupancy,dims),SCHEMES['dda'],dict(constants,ABSOLUTE_TIMES='true'))
        encoder=device.create_command_encoder();compute=encoder.begin_compute_pass()
        compute.set_pipeline(primary['pipeline']);compute.set_bind_group(0,primary['group']);compute.dispatch_workgroups((args.width+7)//8,(args.height+7)//8);compute.end();device.queue.submit([encoder.finish()])
        primary_pixels=np.frombuffer(device.queue.read_buffer(primary['result']),np.float32).reshape(args.height,args.width,4)
        rays,workload=diffuse_rays(camera,args.width,args.height,primary_pixels,lo,cell)
        ray_buffer=device.create_buffer_with_data(data=rays,usage=wgpu.BufferUsage.STORAGE)
        constants['RAY_COUNT']=len(rays)
    entry='main' if ray_buffer is None else 'test_main'
    modes, context = prepare_schemes(device, names, occupancy, dims, constants,
        repeats=args.build_repeats, packed_full_levels=args.packed_full_levels,
        entry_point=entry,inputs=ray_buffer,result_count=args.width*args.height)
    roma_storage = None
    if args.roma:
        from roma import build_roma, compile_roma
        roma_storage = build_roma(device, occupancy, dims, constants, angular=args.roma_angular,
            seed=args.roma_seed, repeats=args.roma_build_repeats,resolution=args.roma_resolution)
        for snap in ([True, False] if args.roma == 'both' else [args.roma == 'snap']):
            for any_hit in ([False,True] if args.roma_query=='both' else [args.roma_query=='any']):
                modes.append(compile_roma(device, roma_storage, constants, snap,any_hit=any_hit,
                    inputs=ray_buffer,result_count=args.width*args.height))
    if args.with_sdf:
        # Reuse the established SDF source; traversal schemes do not depend on it.
        from compare_enhanced import build_shader
        sampler = device.create_sampler(min_filter='linear', mag_filter='linear', mipmap_filter='nearest',
            address_mode_u='clamp-to-edge', address_mode_v='clamp-to-edge', address_mode_w='clamp-to-edge')
        for omega in args.sdf_omegas:
            code = build_shader(constants, omega, False)
            if ray_buffer is not None:
                from ray_workloads import explicit_sdf_shader
                code=explicit_sdf_shader(code,args.width*args.height)
            pipeline = device.create_compute_pipeline(layout='auto', compute={
                'module': device.create_shader_module(code=code), 'entry_point': entry})
            result = device.create_buffer(size=args.width*args.height*16, usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
            entries=[
                {'binding': 0, 'resource': texture.create_view()}, {'binding': 1, 'resource': {'buffer': result}},
                {'binding': 2, 'resource': sampler}]
            if ray_buffer is not None:entries.append({'binding':3,'resource':{'buffer':ray_buffer}})
            group = device.create_bind_group(layout=pipeline.get_bind_group_layout(0), entries=entries)
            modes.append(dict(name='sdf' if omega == 1. else f'sdf-{omega:g}', pipeline=pipeline,
                              result=result, group=group, times=[], omega=omega))

    query = device.create_query_set(type='timestamp', count=len(modes)*2)
    timing = device.create_buffer(size=len(modes)*16, usage=wgpu.BufferUsage.QUERY_RESOLVE|wgpu.BufferUsage.COPY_SRC)
    def dispatch(encoder, mode, slot=None):
        writes = {} if slot is None else dict(timestamp_writes={'query_set': query,
            'beginning_of_pass_write_index': slot*2, 'end_of_pass_write_index': slot*2+1})
        compute = encoder.begin_compute_pass(**writes)
        compute.set_pipeline(mode['pipeline']);compute.set_bind_group(0, mode['group'])
        if ray_buffer is None:compute.dispatch_workgroups((args.width+7)//8, (args.height+7)//8)
        else:compute.dispatch_workgroups((args.width*args.height+63)//64)
        compute.end()

    rng = np.random.default_rng(2014)
    for frame in range(args.warmup + args.frames):
        order = rng.permutation(len(modes));encoder = device.create_command_encoder()
        for slot, index in enumerate(order):
            dispatch(encoder, modes[index], slot)
        encoder.resolve_query_set(query, 0, len(modes)*2, timing, 0);device.queue.submit([encoder.finish()])
        ticks = np.frombuffer(device.queue.read_buffer(timing), np.uint64).reshape(-1, 2)
        if frame >= args.warmup:
            for slot, index in enumerate(order):
                modes[index]['times'].append(float(int(ticks[slot,1])-int(ticks[slot,0]))/1e6)
    pixels = {mode['name']: np.frombuffer(device.queue.read_buffer(mode['result']), np.float32).reshape(args.height,args.width,4).copy()
              for mode in modes}
    roma_quality=None
    if args.roma and args.validate:
        from roma import evaluate_quality
        if ray_buffer is None:
            from ray_workloads import camera_rays
            origin,directions=camera_rays(camera,args.width,args.height)
            rays=np.zeros((len(directions),2,4),np.float32);rays[:,0,:3]=origin;rays[:,1,:3]=directions
        roma_quality=evaluate_quality(device,roma_storage,context,constants,rays)
    for name in ('roma-snap','roma-nosnap'):
        if name in pixels and name+'-any' in pixels:
            assert np.array_equal(pixels[name][...,2],pixels[name+'-any'][...,2]),'Any/closest ROMA visibility mismatch'
    validation = None
    if args.validate:
        control = compile_scheme(context, SCHEMES['dda'], dict(constants, ABSOLUTE_TIMES='true'),
            entry_point=entry,inputs=ray_buffer,result_count=args.width*args.height)
        encoder = device.create_command_encoder();dispatch(encoder, control);device.queue.submit([encoder.finish()])
        reference = np.frombuffer(device.queue.read_buffer(control['result']), np.float32).reshape(args.height,args.width,4)
        validation = {}
        for name in names:
            pixel = pixels[name];hit = reference[...,2] > 0;shared = hit & (pixel[...,2] > 0)
            delta = np.abs(pixel[...,0][shared]-reference[...,0][shared])
            item = dict(hit_mismatch_count=int(np.count_nonzero(hit != (pixel[...,2]>0))),
                depth_delta_max=float(delta.max()) if len(delta) else 0.)
            # The original incremental DDA intentionally keeps its historical rounding.
            item['required_match'] = name != 'dda'
            if item['required_match'] and (item['hit_mismatch_count'] or item['depth_delta_max'] > max(2e-4,cell*.002)):
                raise AssertionError(f'{name} differs from absolute-boundary DDA: {item}')
            validation[name] = item

    selection = '-'.join(names) + ('-sdf' if args.with_sdf else '') + ('-full-levels' if args.packed_full_levels else '')
    if args.with_sdf and args.sdf_omegas != [1., 1.2]:
        selection += '-omega-' + '-'.join(f'{x:g}' for x in args.sdf_omegas)
    if args.roma:
        selection += f'-roma-{args.roma}-a{args.roma_angular}-seed{args.roma_seed}-r{args.roma_resolution}-q{args.roma_query}'
    selection += '-'+args.ray_workload
    if args.cube_resolution:selection+=f'-cube-{args.cube_resolution}'
    out = args.output or ROOT/'build/traversal-benchmark'/args.scene/f'cell-{cell:g}'/selection
    out.mkdir(parents=True, exist_ok=True)
    reference_name = names[0] if names else modes[0]['name'];reference = pixels[reference_name];rows = []
    for mode in modes:
        pixel = pixels[mode['name']];hit = pixel[...,2] > 0;shared = hit & (reference[...,2] > 0)
        delta = np.abs(pixel[...,0][shared]-reference[...,0][shared])
        flags = pixel[...,3].astype(np.uint32)
        if mode['name'] == 'sdf': flags <<= 1
        exhausted = int(np.count_nonzero(flags & 2))
        if exhausted: raise AssertionError(f'{mode["name"]} exhausted traversal budget for {exhausted} rays')
        row = dict(name=mode['name'], gpu_ms_median=float(np.median(mode['times'])),
            gpu_ms_p95=float(np.percentile(mode['times'],95)), gpu_ms_samples=mode['times'],
            steps_mean=float(pixel[...,1].mean()), hit_fraction=float(hit.mean()), exhausted_rays=exhausted,
            comparison_reference=reference_name, hit_mismatch_count=int(np.count_nonzero(hit != (reference[...,2]>0))),
            depth_delta_max=float(delta.max()) if len(delta) else 0.)
        if mode['name'] in SCHEMES:
            storage = mode['storage']
            row.update(scheme=mode['scheme'].describe(), storage_key=storage.key,
                trace_storage_bytes=storage.trace_bytes, additional_build_gpu_ms=storage.build_gpu_ms,
                prepare_gpu_ms=generation['generation_timings']['voxelization_total_gpu_ms']['median'] + storage.build_gpu_ms)
        elif mode['name'].startswith('roma-'):
            row.update(snap=mode['snap'],query='any' if mode['any_hit'] else 'closest',steps_unit='32-bit column words fetched',
                trace_storage_bytes=roma_storage['report']['bytes'],
                additional_build_gpu_ms=roma_storage['report']['gpu_ms_median'],
                prepare_gpu_ms=generation['generation_timings']['voxelization_total_gpu_ms']['median']+roma_storage['report']['gpu_ms_median'])
            if mode['any_hit']:row['depth_delta_max']=None
        rows.append(row);np.save(out/f'{mode["name"]}.npy', pixel)
        print({k:v for k,v in row.items() if k not in ('gpu_ms_samples','scheme')}, flush=True)
    report = dict(adapter=dict(adapter.info), scene=args.scene, asset=str(asset), camera=camera, scene_loading=loading,
        selected_schemes=names, timed_modes=[mode['name'] for mode in modes], with_sdf=args.with_sdf,
        sdf_omegas=args.sdf_omegas if args.with_sdf else [],
        roma=roma_storage['report'] if roma_storage else None,
        roma_quality=roma_quality,
        ray_workload=workload,
        cell_world=cell, dimensions=dims.tolist(), image_size=[args.width,args.height],
        scene_bounds=[vertices.min(axis=0).tolist(),vertices.max(axis=0).tolist()],
        field_bounds=[lo.tolist(),hi.tolist()], covers_scene_aabb=True, padding_cells=args.padding_cells,
        measured_rounds=args.frames, warmup_rounds=args.warmup, mode_order='seeded random permutation each round',
        generation=generation, built_structures=context.describe_builds(), validation=validation, rows=rows,
        limitations=['Each selected traversal is independent; storage may be shared during a comparison',
            'Per-tracer storage sizes overlap and are not process peak GPU memory',
            'Optional absolute-DDA validation is untimed and may compile an additional control pipeline',
            'DDA/HDDA hit voxel boxes; SDF hits an interpolated approximate surface; workload recorded separately'])
    (out/'comparison.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(out/'comparison.json')


if __name__ == '__main__':
    main()
