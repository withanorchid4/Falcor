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
    args = parser.parse_args()
    if args.list_schemes:
        print(json.dumps([scheme.describe() for scheme in SCHEMES.values()], ensure_ascii=False, indent=2))
        return
    if 'all' in args.scheme and len(args.scheme) != 1:
        parser.error('Use all alone, or list individual schemes')
    names = list(SCHEMES) if args.scheme == ['all'] else args.scheme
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

    vertices, faces, asset, camera, loading = load_scene(args.scene)
    cell = args.cell_size
    lo = vertices.min(axis=0) - args.padding_cells * cell
    dims = np.ceil((vertices.max(axis=0) + args.padding_cells * cell - lo) / cell).astype(int) + 1
    hi = lo + (dims - 1) * cell
    if int(np.prod(dims)) >= 2**32:
        raise ValueError('Grid exceeds current 32-bit indexing')
    assert np.all(lo <= vertices.min(axis=0)) and np.all(hi >= vertices.max(axis=0))
    adapters = [adapter for adapter in wgpu.gpu.enumerate_adapters_sync() if args.adapter in str(adapter.info)]
    if not adapters:
        raise ValueError(f'No GPU adapter matching {args.adapter!r}')
    adapter = adapters[0]
    size = min(max(int(np.prod(dims))*4, args.width*args.height*16, len(faces)*48), adapter.limits['max-storage-buffer-binding-size'])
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
    modes, context = prepare_schemes(device, names, occupancy, dims, constants,
        repeats=args.build_repeats, packed_full_levels=args.packed_full_levels)
    if args.with_sdf:
        # Reuse the established SDF source; traversal schemes do not depend on it.
        from compare_enhanced import build_shader
        sampler = device.create_sampler(min_filter='linear', mag_filter='linear', mipmap_filter='nearest',
            address_mode_u='clamp-to-edge', address_mode_v='clamp-to-edge', address_mode_w='clamp-to-edge')
        for omega in args.sdf_omegas:
            code = build_shader(constants, omega, False)
            pipeline = device.create_compute_pipeline(layout='auto', compute={
                'module': device.create_shader_module(code=code), 'entry_point': 'main'})
            result = device.create_buffer(size=args.width*args.height*16, usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
            group = device.create_bind_group(layout=pipeline.get_bind_group_layout(0), entries=[
                {'binding': 0, 'resource': texture.create_view()}, {'binding': 1, 'resource': {'buffer': result}},
                {'binding': 2, 'resource': sampler}])
            modes.append(dict(name='sdf' if omega == 1. else f'sdf-{omega:g}', pipeline=pipeline,
                              result=result, group=group, times=[], omega=omega))

    query = device.create_query_set(type='timestamp', count=len(modes)*2)
    timing = device.create_buffer(size=len(modes)*16, usage=wgpu.BufferUsage.QUERY_RESOLVE|wgpu.BufferUsage.COPY_SRC)
    def dispatch(encoder, mode, slot=None):
        writes = {} if slot is None else dict(timestamp_writes={'query_set': query,
            'beginning_of_pass_write_index': slot*2, 'end_of_pass_write_index': slot*2+1})
        compute = encoder.begin_compute_pass(**writes)
        compute.set_pipeline(mode['pipeline']);compute.set_bind_group(0, mode['group'])
        compute.dispatch_workgroups((args.width+7)//8, (args.height+7)//8);compute.end()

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
    validation = None
    if args.validate:
        control = compile_scheme(context, SCHEMES['dda'], dict(constants, ABSOLUTE_TIMES='true'))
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
    out = args.output or ROOT/'build/traversal-benchmark'/args.scene/f'cell-{cell:g}'/selection
    out.mkdir(parents=True, exist_ok=True)
    reference_name = names[0];reference = pixels[reference_name];rows = []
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
        rows.append(row);np.save(out/f'{mode["name"]}.npy', pixel)
        print({k:v for k,v in row.items() if k not in ('gpu_ms_samples','scheme')}, flush=True)
    report = dict(adapter=dict(adapter.info), scene=args.scene, asset=str(asset), camera=camera, scene_loading=loading,
        selected_schemes=names, timed_modes=[mode['name'] for mode in modes], with_sdf=args.with_sdf,
        sdf_omegas=args.sdf_omegas if args.with_sdf else [],
        cell_world=cell, dimensions=dims.tolist(), image_size=[args.width,args.height],
        scene_bounds=[vertices.min(axis=0).tolist(),vertices.max(axis=0).tolist()],
        field_bounds=[lo.tolist(),hi.tolist()], covers_scene_aabb=True, padding_cells=args.padding_cells,
        measured_rounds=args.frames, warmup_rounds=args.warmup, mode_order='seeded random permutation each round',
        generation=generation, built_structures=context.describe_builds(), validation=validation, rows=rows,
        limitations=['Each selected traversal is independent; storage may be shared during a comparison',
            'Per-tracer storage sizes overlap and are not process peak GPU memory',
            'Optional absolute-DDA validation is untimed and may compile an additional control pipeline',
            'DDA/HDDA hit voxel boxes; SDF hits an interpolated approximate surface; primary rays only'])
    (out/'comparison.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(out/'comparison.json')


if __name__ == '__main__':
    main()
