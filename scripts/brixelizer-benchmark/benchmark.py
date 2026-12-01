"""Isolated Brixelizer-inspired traversal experiment; never changes existing tracers."""
# Archived source only: the retired adapter must not be run or imported.
raise RuntimeError('Legacy Brixelizer adapter retired on 2026-12-01; use amd-brixelizer-native or aabb-roma-brick-snap16 in Falcor')

import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np
import wgpu

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
COMMON = ROOT / 'scripts/sdf-benchmark'
sys.path.insert(0, str(COMMON))
from gpu_generate import generate
from scene_inputs import load_scene
from shader_utils import specialize_shader as _specialize_shader


def specialize_shader(shader, constants):
    # LO is a prefix of LOCAL_LIMIT; substitute longer names first.
    return _specialize_shader(shader, dict(sorted(constants.items(), key=lambda kv: -len(kv[0]))))


def buf(device, size, extra=0):
    return device.create_buffer(size=max(4, int(size)), usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC | extra)


def pipeline(device, code, entry='main'):
    return device.create_compute_pipeline(layout='auto', compute={'module': device.create_shader_module(code=code), 'entry_point': entry})


def bind(device, pipe, resources):
    return device.create_bind_group(layout=pipe.get_bind_group_layout(0), entries=[
        {'binding': n, 'resource': {'buffer': r} if isinstance(r, wgpu.GPUBuffer) else r} for n, r in resources.items()])


def dispatch(encoder, pipe, group, groups, query=None, slot=0):
    kwargs = {} if query is None else {'timestamp_writes': {'query_set': query, 'beginning_of_pass_write_index': slot*2, 'end_of_pass_write_index': slot*2+1}}
    cp = encoder.begin_compute_pass(**kwargs)
    cp.set_pipeline(pipe); cp.set_bind_group(0, group); cp.dispatch_workgroups(*map(int, groups)); cp.end()


def build(device, field, dims, constants, repeats=5):
    """GPU classify/compact, 5-bit bottom AABBs, top AABBs, and exact R8 brick atlas."""
    started = time.perf_counter()
    bd = (dims + 5)//7; md = (bd+3)//4; td = (bd+15)//16
    bricks = buf(device, np.prod(bd)*8)
    middle = buf(device, np.prod(md)*4)
    top = buf(device, np.prod(td)*32)
    counter = buf(device, 4, wgpu.BufferUsage.COPY_DST)
    code = HERE.joinpath('build.wgsl').read_text()
    source = specialize_shader(code, dict(constants, AX=1, AY=1, AZ=1))
    pipes = {s: pipeline(device, source, s) for s in ('classify', 'build_middle', 'build_top')}
    groups = {
        'classify': bind(device, pipes['classify'], {0: field.create_view(), 1: bricks, 2: counter}),
        'build_middle': bind(device, pipes['build_middle'], {1: bricks, 3: middle}),
        'build_top': bind(device, pipes['build_top'], {3: middle, 4: top})}
    e = device.create_command_encoder(); dispatch(e, pipes['classify'], groups['classify'], bd); device.queue.submit([e.finish()])
    count = int(np.frombuffer(device.queue.read_buffer(counter), np.uint32)[0])
    # Atlas rows must be 256-byte aligned for buffer->texture copies.
    def power2(value): return 1 << (max(1, int(np.ceil(value)))-1).bit_length()
    ax = max(32, power2(max(1, count)**(1/3)))
    ay = power2(np.sqrt(max(1, count)/ax))
    az = power2(max(1, count)/(ax*ay))
    atlas_dims = (ax*8, ay*8, az*8)
    if max(atlas_dims) > device.limits['max-texture-dimension-3d']:
        raise ValueError(f'Atlas exceeds device 3D texture limit: {atlas_dims}')
    atlas = device.create_texture(size=atlas_dims, dimension='3d', format='r8unorm',
        usage=wgpu.TextureUsage.TEXTURE_BINDING | wgpu.TextureUsage.COPY_DST | wgpu.TextureUsage.COPY_SRC)
    words = buf(device, np.prod(atlas_dims))
    pipes['fill_atlas'] = pipeline(device, specialize_shader(code, dict(constants, AX=ax, AY=ay, AZ=az)), 'fill_atlas')
    groups['fill_atlas'] = bind(device, pipes['fill_atlas'], {0: field.create_view(), 1: bricks, 5: words})
    sizes = [bd, (md+3)//4, (td+3)//4, bd]
    query = device.create_query_set(type='timestamp', count=10)
    ticks = device.create_buffer(size=80, usage=wgpu.BufferUsage.QUERY_RESOLVE | wgpu.BufferUsage.COPY_SRC)
    samples = []
    for rep in range(2+repeats):
        device.queue.write_buffer(counter, 0, np.zeros(1, np.uint32))
        e = device.create_command_encoder()
        for slot, ((name, pipe), size) in enumerate(zip(pipes.items(), sizes)):
            dispatch(e, pipe, groups[name], size, query, slot)
        e.copy_buffer_to_texture({'buffer': words, 'bytes_per_row': atlas_dims[0], 'rows_per_image': atlas_dims[1]},
            {'texture': atlas}, atlas_dims)
        cp = e.begin_compute_pass(timestamp_writes={'query_set': query, 'beginning_of_pass_write_index': 8, 'end_of_pass_write_index': 9}); cp.end()
        e.resolve_query_set(query, 0, 10, ticks, 0); device.queue.submit([e.finish()])
        ts = np.frombuffer(device.queue.read_buffer(ticks), np.uint64).reshape(-1, 2)
        if rep >= 2:
            row = {name: (int(ts[k, 1])-int(ts[k, 0]))/1e6 for k, name in enumerate(pipes)}
            row['total_gpu_ms'] = (int(ts[4, 1])-int(ts[0, 0]))/1e6
            samples.append(row)
    actual_count = int(np.frombuffer(device.queue.read_buffer(counter), np.uint32)[0])
    assert actual_count == count
    # Independent data check: sparse tile bytes must exactly equal the dense samples.
    mapping = np.frombuffer(device.queue.read_buffer(bricks), np.uint32).reshape(-1, 2)
    ids = np.flatnonzero(mapping[:, 0] != 0xffffffff)
    rng = np.random.default_rng(20261125)
    checks = 0
    for i in rng.choice(ids, min(16, len(ids)), replace=False):
        b = np.array([i % bd[0], (i//bd[0]) % bd[1], i//(bd[0]*bd[1])])
        n = int(mapping[i, 0]); tile = (n % ax*8, (n//ax) % ay*8, n//(ax*ay)*8)
        packed = device.queue.read_texture({'texture': atlas, 'origin': tile}, {'bytes_per_row': 256, 'rows_per_image': 8}, (8, 8, 8))
        actual = np.frombuffer(packed, np.uint8).reshape(8, 8, 256)[:, :, :8]
        # Last bricks can extend outside the field: the build clamps border samples.
        origin = b*7; extent = np.minimum(8, dims-origin)
        raw = device.queue.read_texture({'texture': field, 'origin': tuple(map(int, origin))},
            {'bytes_per_row': 256, 'rows_per_image': int(extent[1])}, tuple(map(int, extent)))
        expected = np.frombuffer(raw, np.uint8).reshape(int(extent[2]), int(extent[1]), 256)[:, :, :int(extent[0])]
        expected = np.pad(expected, [(0, 8-int(extent[2])), (0, 8-int(extent[1])), (0, 8-int(extent[0]))], mode='edge')
        assert np.array_equal(actual, expected), f'Atlas copy mismatch at {b}'
        checks += 512
    summary = {key: float(np.median([s[key] for s in samples])) for key in samples[0]}
    report = dict(brick_grid=bd.tolist(), active_bricks=count, possible_bricks=int(np.prod(bd)), atlas_dimensions=atlas_dims,
        atlas_mib=int(np.prod(atlas_dims))/2**20, hierarchy_mib=(bricks.size+middle.size+top.size)/2**20,
        gpu_ms_median=summary, gpu_samples=samples, exact_atlas_samples_checked=checks,
        setup_wall_seconds=time.perf_counter()-started)
    return dict(atlas=atlas, bricks=bricks, middle=middle, top=top, report=report)


def compare(device, field, sparse, constants, width, height, warmup, frames, supplied_rays=None, manual=False):
    sampler = device.create_sampler(min_filter='linear', mag_filter='linear', address_mode_u='clamp-to-edge', address_mode_v='clamp-to-edge', address_mode_w='clamp-to-edge')
    data = np.zeros((2, 4), np.float32) if supplied_rays is None else supplied_rays.reshape(-1, 4)
    ray_buffer = device.create_buffer_with_data(data=data, usage=wgpu.BufferUsage.STORAGE)
    modes = []
    cases = [('sdf', False, 512), ('brixelizer-dense', False, 512), ('brixelizer-atlas', True, 512), ('brixelizer-atlas-8', True, 8)]
    if manual: cases = cases[1:3]
    for name, atlas, limit in cases:
        code = COMMON.joinpath('trace_godot.wgsl').read_text() if name == 'sdf' else HERE.joinpath('trace.wgsl').read_text()
        if supplied_rays is not None and name == 'sdf':
            # Explicit rays are only used by the isolated port's analytic self-check.
            continue
        source = specialize_shader(code, dict(constants, USE_ATLAS=str(atlas).lower(), LOCAL_LIMIT=limit, MANUAL_FILTER=str(manual).lower(),
            ATLAS_X=sparse['report']['atlas_dimensions'][0], ATLAS_Y=sparse['report']['atlas_dimensions'][1],
            ATLAS_Z=sparse['report']['atlas_dimensions'][2],
            RAY_COUNT=0 if supplied_rays is None else len(supplied_rays)))
        pipe = pipeline(device, source)
        result = buf(device, width*height*16)
        resources = {0: (sparse['atlas'] if atlas else field).create_view(), 1: result, 2: sampler}
        if name != 'sdf': resources.update({3: sparse['bricks'], 4: sparse['middle'], 5: sparse['top'], 6: ray_buffer})
        group = bind(device, pipe, resources)
        modes.append(dict(name=name, pipeline=pipe, result=result, group=group, times=[]))
    query = device.create_query_set(type='timestamp', count=len(modes)*2)
    ticks = device.create_buffer(size=len(modes)*16, usage=wgpu.BufferUsage.QUERY_RESOLVE | wgpu.BufferUsage.COPY_SRC)
    rng = np.random.default_rng(20261125)
    for frame in range(warmup+frames):
        order = rng.permutation(len(modes)); e = device.create_command_encoder()
        for slot, idx in enumerate(order):
            m = modes[idx]; dispatch(e, m['pipeline'], m['group'], ((width+7)//8, (height+7)//8, 1), query, slot)
        e.resolve_query_set(query, 0, len(modes)*2, ticks, 0); device.queue.submit([e.finish()])
        ts = np.frombuffer(device.queue.read_buffer(ticks), np.uint64).reshape(-1, 2)
        if frame >= warmup:
            for slot, idx in enumerate(order): modes[idx]['times'].append((int(ts[slot, 1])-int(ts[slot, 0]))/1e6)
    pixels = {m['name']: np.frombuffer(device.queue.read_buffer(m['result']), np.float32).reshape(height, width, 4).copy() for m in modes}
    rows = []
    ref = pixels.get('sdf', pixels['brixelizer-dense']); rhit = ref[..., 2] > 0
    for m in modes:
        p = pixels[m['name']]; hit = p[..., 2] > 0; shared = hit & rhit
        delta = np.abs(p[..., 0][shared]-ref[..., 0][shared]); flags = p[..., 3].astype(np.uint32)
        if not np.all(np.isfinite(p)): raise AssertionError(f'Nonfinite output: {m["name"]}')
        rows.append(dict(name=m['name'], median_ms=float(np.median(m['times'])), p95_ms=float(np.percentile(m['times'], 95)),
            samples_ms=m['times'], mean_sdf_samples=float(p[..., 1].mean()), hit_fraction=float(hit.mean()),
            hit_disagreement_fraction=float((hit != rhit).mean()), lost_hit_fraction=float((rhit & ~hit).mean()),
            depth_delta_p95=float(np.percentile(delta, 95)) if len(delta) else 0,
            depth_delta_over_cell_fraction=float((delta>float(constants['CELL'])).mean()) if len(delta) else 0,
            local_cap_ray_fraction=float(((flags&1)!=0).mean()) if m['name'] != 'sdf' else 0,
            exhausted_rays=int(np.count_nonzero((flags&2)!=0)) if m['name'] != 'sdf' else int(np.count_nonzero(flags))))
    dense = pixels['brixelizer-dense']; atlas = pixels['brixelizer-atlas']
    shared = (dense[..., 2]>0) & (atlas[..., 2]>0)
    delta = np.abs(dense[..., 0][shared]-atlas[..., 0][shared])
    validation = dict(atlas_dense_hit_mismatch=int(np.count_nonzero(dense[..., 2] != atlas[..., 2])),
        atlas_dense_depth_max=float(delta.max()) if len(delta) else 0,
        atlas_dense_depth_p95=float(np.percentile(delta, 95)) if len(delta) else 0,
        atlas_dense_depth_over_cell_count=int(np.count_nonzero(delta>float(constants['CELL']))))
    # Hardware filtering has different normalized-coordinate rounding in the atlas.
    # Record those differences; do not silently treat equal bytes as equal ray paths.
    for row in rows:
        row['speedup_vs_sdf'] = rows[0]['median_ms']/row['median_ms']
    return rows, validation, pixels


def self_check(device):
    """Empty grid and analytic planar slab, both directions and parallel axes."""
    results = []
    # More than two top-level stamps, with incomplete final bricks on all axes.
    dims = np.array([233, 121, 122]); shape = tuple(map(int, dims))
    for empty in (True, False):
        data = np.full(tuple(dims[::-1]), 255, np.uint8)
        if not empty:
            # Same signed encoding as the existing generator: -1 at slab center.
            values = np.minimum(255, np.abs(np.arange(dims[0])-196)+1); values[196] = 0
            data[:] = values
        field = device.create_texture(size=shape, dimension='3d', format='r8unorm', usage=wgpu.TextureUsage.TEXTURE_BINDING | wgpu.TextureUsage.COPY_DST | wgpu.TextureUsage.COPY_SRC)
        device.queue.write_texture({'texture': field}, data, {'bytes_per_row': shape[0], 'rows_per_image': shape[1]}, shape)
        c = dict(NX=shape[0], NY=shape[1], NZ=shape[2], WIDTH=12, HEIGHT=1, CELL='1.0', LO='0,0,0')
        sparse = build(device, field, dims, c, repeats=1)
        rays = np.zeros((12, 2, 4), np.float32)
        rays[:, 0, :3] = [[0, 14, 10], [232, 14, 10], [-1, 14, 10], [233, 14, 10], [0, 0, 0], [0, 121, 10],
            [196, 14, 10], [0, 14, 10], [0, 120, 121], [200, 14, 10], [0, 10, 10], [196, 14, 10]]
        rays[:, 1, :3] = [[1, 0, 0], [-1, 0, 0], [1, 0, 0], [-1, 0, 0], [1, 0, 0], [1, 0, 0],
            [1, 0, 0], [0, 1, 0], [1, 0, 0], [1, 0, 0], [1, .2, .1], [0, 1, 0]]
        rays[:, 1, :3] /= np.linalg.norm(rays[:, 1, :3], axis=1, keepdims=True)
        rows, validation, pixels = compare(device, field, sparse, c, 12, 1, 1, 1, rays)
        expected = np.zeros(12, bool) if empty else np.array([1, 1, 1, 1, 1, 0, 1, 0, 1, 0, 1, 1], bool)
        for name, p in pixels.items():
            assert np.array_equal(p[0, :, 2]>0, expected), (empty, name, p.tolist())
            assert not np.any(p[..., 3]), (empty, name, 'budget flag')
            if not empty:
                # d=.05 is .525 cells from the sample. Ordinary discrete-SDF
                # sphere tracing can land inside that band rather than on its root.
                point = rays[expected, 0, 0]+p[0, expected, 0]*rays[expected, 1, 0]
                assert np.all(np.abs(point-196) <= .526), (name, point)
        results.append(dict(empty=empty, analytic_rays=12, **validation))
    return results


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--scene', choices=['sponza', 'emerald-square'], default='sponza')
    p.add_argument('--cell-size', type=float, default=.2)
    p.add_argument('--width', type=int, default=1920); p.add_argument('--height', type=int, default=1080)
    p.add_argument('--warmup', type=int, default=20); p.add_argument('--frames', type=int, default=100)
    p.add_argument('--self-check-only', action='store_true'); a = p.parse_args()
    if min(a.width, a.height, a.frames, a.warmup) < 1 or not np.isfinite(a.cell_size) or a.cell_size<=0: p.error('Positive finite parameters required')
    adapter = next(x for x in wgpu.gpu.enumerate_adapters_sync() if '5070' in str(x.info))
    device = adapter.request_device_sync(required_features=['timestamp-query'], required_limits={
        'max-storage-buffer-binding-size': adapter.limits['max-storage-buffer-binding-size'], 'max-buffer-size': adapter.limits['max-buffer-size']})
    checks = self_check(device)
    print({'self_check': checks}, flush=True)
    check_path = ROOT/'build/brixelizer-comparison/self-check.json'
    check_path.parent.mkdir(parents=True, exist_ok=True)
    check_path.write_text(json.dumps(checks, indent=2), encoding='utf-8')
    if a.self_check_only: return
    vertices, faces, asset, camera, scene_meta = load_scene(a.scene)
    lo = vertices.min(axis=0)-3*a.cell_size
    dims = np.ceil((vertices.max(axis=0)+3*a.cell_size-lo)/a.cell_size).astype(int)+1
    if int(np.prod(dims)) >= 2**32 or max(dims) > device.limits['max-texture-dimension-3d']: raise ValueError('Whole-scene grid exceeds device/index limits')
    c = dict(NX=int(dims[0]), NY=int(dims[1]), NZ=int(dims[2]), WIDTH=a.width, HEIGHT=a.height,
        CELL=repr(a.cell_size), LO=','.join(str(float(x)) for x in lo))
    if a.scene != 'sponza':
        c.update(CAMERA_POSITION=','.join(str(x) for x in camera['position']),
            CAMERA_FORWARD=','.join(str(float(x)) for x in np.array(camera['target'])-camera['position']),
            CAMERA_UP=','.join(str(x) for x in camera['up']), TAN_HALF_FOV=str(camera['frameHeight']/(2*camera['focalLength'])))
    field, generation = generate(device, vertices, faces, lo, dims, a.cell_size, repeats=3, godot=True)
    sparse = build(device, field, dims, c)
    print({'sparse_build': sparse['report']}, flush=True)
    rows, validation, pixels = compare(device, field, sparse, c, a.width, a.height, a.warmup, a.frames)
    exact_rows, exact_validation, _ = compare(device, field, sparse, c, a.width, a.height, 1, 1, manual=True)
    if any(row['exhausted_rays'] for row in exact_rows):
        raise AssertionError('Identical-weight filtering control exceeded the tracing budget')
    if exact_validation['atlas_dense_hit_mismatch'] or exact_validation['atlas_dense_depth_max'] > a.cell_size*.001:
        raise AssertionError(f'Identical-weight filtering check failed: {exact_validation}')
    validation['manual_identical_weights'] = exact_validation
    for row in rows: print({k: v for k, v in row.items() if k != 'samples_ms'}, flush=True)
    # Failing full budgets are never accepted as a successful traversal result.
    for row in rows:
        if row['name'] != 'brixelizer-atlas-8' and row['exhausted_rays']: raise AssertionError(row)
    report = dict(adapter=dict(adapter.info), scene=a.scene, asset=str(asset), camera=camera, scene_loading=scene_meta,
        cell_size=a.cell_size, dimensions=dims.tolist(), field_bounds=[lo.tolist(), (lo+(dims-1)*a.cell_size).tolist()],
        covers_scene_aabb=bool(np.all(lo<=vertices.min(axis=0)) and np.all(lo+(dims-1)*a.cell_size>=vertices.max(axis=0))),
        image_size=[a.width, a.height], warmup=a.warmup, frames=a.frames, randomized_order_seed=20261125,
        self_check=checks, generation=generation, sparse_build=sparse['report'], validation=validation, rows=rows,
        reference='FidelityFX-SDK v1.1.4 / ffx_brixelizer_trace_ops.h / FfxBrixelizerTraverseRaw',
        adaptations=['No cascades; whole scene covered by a variable-sized brick grid',
            'Eight shared sample points over seven fine-grid intervals; exact original R8 bytes',
            'Conservative AABBs include full trilinear support of nonpositive samples',
            'Same .05 fine-cell hit threshold and d*cell step as original SDF',
            '512 global SDF samples and 4096 hierarchy visits; separate local-eight-step diagnostic',
            'Standalone WGSL port; original Godot voxelization/JFA builder reused read-only, not AMD field generation',
            'No wave/cascade selection, GI shading, dynamic updates, or AMD-specific intrinsics'])
    out = ROOT/'build/brixelizer-comparison'/a.scene/f'cell-{a.cell_size:g}'
    out.mkdir(parents=True, exist_ok=True)
    out.joinpath('results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    for name, pixel in pixels.items(): np.save(out/f'{name}.npy', pixel)
    print({'report': str(out/'results.json'), 'validation': validation}, flush=True)


if __name__ == '__main__': main()
