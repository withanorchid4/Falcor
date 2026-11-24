"""Paired 2014 over-relaxation comparison on one shared GPU-generated scene field."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import open3d as o3d
from PIL import Image
import wgpu
from gpu_generate import generate
from scene_inputs import load_scene
from hdda import build_hierarchy, build_packed_hierarchy

ROOT=Path(__file__).resolve().parents[2]


def specialize_shader(shader,constants):
    if 'CAMERA_POSITION' in constants:
        shader=shader.replace('vec3<f32>(-9.0,1.6,0.0)','vec3<f32>($CAMERA_POSITION)')
        shader=shader.replace('vec3<f32>(17.0,0.9,0.0)','vec3<f32>($CAMERA_FORWARD)')
        shader=shader.replace('vec3<f32>(0,1,0)','vec3<f32>($CAMERA_UP)')
        shader=shader.replace('(12.0/18.0)','$TAN_HALF_FOV')
    for key,value in {'ABSOLUTE_TIMES':'false',**constants}.items():
        shader=shader.replace('$'+key,str(value))
    return shader


def build_shader(constants,omega,screen):
    base=Path(__file__).with_name('trace_godot.wgsl').read_text()
    prefix=base[:base.index('    var steps=')]
    config=f'const INITIAL_OMEGA:f32={omega};\nconst SCREEN_SPACE:bool={str(screen).lower()};\nconst PIXEL_RADIUS:f32={float(constants.get("TAN_HALF_FOV",12/18))/constants["HEIGHT"]};\n'
    shader=config+prefix+Path(__file__).with_name('enhanced_loop.wgsl').read_text()
    if omega==1.0 and not screen:
        shader=base
    return specialize_shader(shader,constants)


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--scene',choices=('sponza','emerald-square'),default='sponza')
    p.add_argument('--padding-cells',type=int,default=3)
    grid_options=p.add_mutually_exclusive_group()
    grid_options.add_argument('--cell-size',type=float,default=None,help='World-space cell size, default 0.2')
    p.add_argument('--fixed-only',action='store_true',help='Only compare the matched 0.05-cell criterion')
    p.add_argument('--force-split',action='store_true',help='Exercise split seed storage on small grids')
    p.add_argument('--include-dda',action='store_true',help='Compare DDA with ordinary and enhanced SDF on shared voxelization')
    p.add_argument('--include-hdda',action='store_true',help='Compare HDDA, DDA, ordinary SDF and omega 1.2 SDF')
    p.add_argument('--include-packed-hdda',action='store_true',help='Add Godot-style block-packed HDDA alongside the original HDDA')
    p.add_argument('--packed-full-levels',action='store_true',help='Keep all original binary skip levels in the block-packed tracer')
    p.add_argument('--dda-only',action='store_true',help='Build occupancy only and trace DDA, without JFA')
    grid_options.add_argument('--resolution',type=int,default=None,help='Legacy longest-axis cell count')
    p.add_argument('--width',type=int,default=1920)
    p.add_argument('--height',type=int,default=1080)
    p.add_argument('--frames',type=int,default=100)
    p.add_argument('--warmup',type=int,default=20)
    a=p.parse_args()
    if a.packed_full_levels: a.include_packed_hdda=True
    if a.include_packed_hdda: a.include_hdda=True
    if a.dda_only or a.include_hdda: a.include_dda=True
    if a.cell_size is None and a.resolution is None: a.cell_size=.2
    if (a.resolution is not None and a.resolution<1) or min(a.width,a.height,a.frames,a.warmup)<1:
        p.error('All numeric parameters must be positive')
    if a.padding_cells<1: p.error('At least one padding cell is required')
    if a.cell_size is not None and (not np.isfinite(a.cell_size) or a.cell_size<=0): p.error('Cell size must be finite and positive')
    out=ROOT/('build/hdda-packed-only' if a.include_packed_hdda and a.dda_only else 'build/hdda-packed-comparison' if a.include_packed_hdda else 'build/hdda-only' if a.include_hdda and a.dda_only else 'build/hdda-comparison' if a.include_hdda else 'build/dda-only' if a.dda_only else ('build/dda-comparison' if a.include_dda else 'build/sdf-enhanced-comparison'))
    if a.packed_full_levels: out=out/'full-levels'
    if a.scene!='sponza': out=out/a.scene
    out=out/(f'cell-{a.cell_size:g}' if a.cell_size is not None else str(a.resolution))
    out.mkdir(parents=True,exist_ok=True)
    vertices,faces,asset,camera,scene_meta=load_scene(a.scene)
    cell=a.cell_size if a.cell_size is not None else float(np.ptp(vertices,axis=0).max()/a.resolution)
    lo=vertices.min(axis=0)-a.padding_cells*cell
    dims=np.ceil((vertices.max(axis=0)+a.padding_cells*cell-lo)/cell).astype(int)+1
    hi=lo+(dims-1)*cell
    covers=bool(np.all(lo<=vertices.min(axis=0)) and np.all(hi>=vertices.max(axis=0)))
    assert covers,'Distance field must cover the entire scene AABB'
    if int(np.prod(dims))>=2**32: raise ValueError('Grid exceeds 32-bit seed indexing')
    adapter=next(x for x in wgpu.gpu.enumerate_adapters_sync() if '5070' in str(x.info))
    size=min(max(int(np.prod(dims))*4,a.width*a.height*16,len(faces)*48),adapter.limits['max-storage-buffer-binding-size'])
    device=adapter.request_device_sync(required_features=['timestamp-query'],required_limits={'max-buffer-size':size,'max-storage-buffer-binding-size':size})
    generated=generate(device,vertices,faces,lo,dims,cell,repeats=3,godot=True,force_split=a.force_split,
        return_occupancy=a.include_dda,occupancy_only=a.dda_only)
    texture,generation=generated[:2]
    occupancy_info=generated[2] if a.include_dda else None
    constants=dict(NX=int(dims[0]),NY=int(dims[1]),NZ=int(dims[2]),WIDTH=a.width,HEIGHT=a.height,CELL=repr(cell),LO=','.join(str(float(x)) for x in lo))
    if a.scene!='sponza':
        constants.update(CAMERA_POSITION=','.join(str(x) for x in camera['position']),
            CAMERA_FORWARD=','.join(str(float(x)) for x in np.array(camera['target'])-camera['position']),
            CAMERA_UP=','.join(str(x) for x in camera['up']),TAN_HALF_FOV=str(camera['frameHeight']/(2*camera['focalLength'])))
    sampler=device.create_sampler(min_filter='linear',mag_filter='linear',mipmap_filter='nearest',address_mode_u='clamp-to-edge',address_mode_v='clamp-to-edge',address_mode_w='clamp-to-edge')
    modes=[]
    groups=[] if a.dda_only else [(False,[1.0,1.2] if a.include_dda else [1.0,1.1,1.2,1.4,1.6])]
    if not a.fixed_only and not a.include_dda: groups.append((True,[1.0,1.2]))
    for screen,omegas in groups:
        for omega in omegas:
            name=f'{"screen" if screen else "fixed"}-omega-{omega:.1f}'
            shader=build_shader(constants,omega,screen)
            module=device.create_shader_module(code=shader)
            pipeline=device.create_compute_pipeline(layout='auto',compute={'module':module,'entry_point':'main'})
            result=device.create_buffer(size=a.width*a.height*16,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
            group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[{'binding':0,'resource':texture.create_view()}, {'binding':1,'resource':{'buffer':result}}, {'binding':2,'resource':sampler}])
            modes.append(dict(name=name,omega=omega,screen=screen,pipeline=pipeline,result=result,group=group,times=[]))
    if a.include_dda:
        dda_constants=dict(constants,BITSET=str(occupancy_info['bitset']).lower(),RAY_COUNT=0)
        shader=specialize_shader(Path(__file__).with_name('trace_dda.wgsl').read_text(),dda_constants)
        module=device.create_shader_module(code=shader)
        pipeline=device.create_compute_pipeline(layout='auto',compute={'module':module,'entry_point':'main'})
        result=device.create_buffer(size=a.width*a.height*16,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
        group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[
            {'binding':0,'resource':{'buffer':occupancy_info['buffer']}}, {'binding':1,'resource':{'buffer':result}}])
        modes.append(dict(name='dda',omega=None,screen=False,pipeline=pipeline,result=result,group=group,times=[]))
    hierarchy_report=None
    if a.include_hdda:
        hierarchy,hierarchy_constants,hierarchy_report=build_hierarchy(device,occupancy_info,dims)
        shader=specialize_shader(Path(__file__).with_name('trace_hdda.wgsl').read_text(),dict(dda_constants,**hierarchy_constants))
        pipeline=device.create_compute_pipeline(layout='auto',compute={'module':device.create_shader_module(code=shader),'entry_point':'main'})
        result=device.create_buffer(size=a.width*a.height*16,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
        group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[
            {'binding':0,'resource':{'buffer':occupancy_info['buffer']}}, {'binding':1,'resource':{'buffer':result}},
            {'binding':3,'resource':{'buffer':hierarchy}}])
        modes.append(dict(name='hdda',omega=None,screen=False,pipeline=pipeline,result=result,group=group,times=[]))
    packed_report=None
    if a.include_packed_hdda:
        packed,packed_constants,packed_report=build_packed_hierarchy(device,occupancy_info,dims,full_levels=a.packed_full_levels)
        shader=specialize_shader(Path(__file__).with_name('trace_hdda_packed.wgsl').read_text(),dict(dda_constants,**packed_constants))
        pipeline=device.create_compute_pipeline(layout='auto',compute={'module':device.create_shader_module(code=shader),'entry_point':'main'})
        result=device.create_buffer(size=a.width*a.height*16,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
        group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[
            {'binding':1,'resource':{'buffer':result}}, {'binding':3,'resource':{'buffer':packed}}])
        modes.append(dict(name='hdda-packed',omega=None,screen=False,pipeline=pipeline,result=result,group=group,times=[]))
    query=device.create_query_set(type='timestamp',count=len(modes)*2)
    times=device.create_buffer(size=len(modes)*16,usage=wgpu.BufferUsage.QUERY_RESOLVE|wgpu.BufferUsage.COPY_SRC)

    def dispatch(encoder,pipeline,group,slot=None):
        kwargs={} if slot is None else dict(timestamp_writes={'query_set':query,'beginning_of_pass_write_index':slot*2,'end_of_pass_write_index':slot*2+1})
        compute=encoder.begin_compute_pass(**kwargs)
        compute.set_pipeline(pipeline);compute.set_bind_group(0,group)
        compute.dispatch_workgroups((a.width+7)//8,(a.height+7)//8);compute.end()

    rng=np.random.default_rng(2014)
    for frame in range(a.warmup+a.frames):
        order=rng.permutation(len(modes))
        encoder=device.create_command_encoder()
        for slot,idx in enumerate(order):
            m=modes[idx];dispatch(encoder,m['pipeline'],m['group'],slot)
        encoder.resolve_query_set(query,0,len(modes)*2,times,0)
        device.queue.submit([encoder.finish()])
        ticks=np.frombuffer(device.queue.read_buffer(times),np.uint64).reshape(-1,2)
        if frame>=a.warmup:
            for slot,idx in enumerate(order):
                modes[idx]['times'].append(float(int(ticks[slot,1])-int(ticks[slot,0]))/1e6)
    pixels={m['name']:np.frombuffer(device.queue.read_buffer(m['result']),np.float32).reshape(a.height,a.width,4).copy() for m in modes}
    hdda_validation=None
    if a.include_hdda:
        # Untimed numerical control: same ordinary DDA, absolute boundary times.
        # Keep the original incremental DDA untouched in the timed comparison.
        shader=specialize_shader(Path(__file__).with_name('trace_dda.wgsl').read_text(),dict(dda_constants,ABSOLUTE_TIMES='true'))
        pipeline=device.create_compute_pipeline(layout='auto',compute={'module':device.create_shader_module(code=shader),'entry_point':'main'})
        validation_result=device.create_buffer(size=a.width*a.height*16,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
        validation_group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[
            {'binding':0,'resource':{'buffer':occupancy_info['buffer']}}, {'binding':1,'resource':{'buffer':validation_result}}])
        encoder=device.create_command_encoder();dispatch(encoder,pipeline,validation_group);device.queue.submit([encoder.finish()])
        dda=np.frombuffer(device.queue.read_buffer(validation_result),np.float32).reshape(a.height,a.width,4)
        hdda=pixels['hdda'];hit=dda[...,2]>0
        mismatch=int(np.count_nonzero(hit!=(hdda[...,2]>0)))
        errors=np.abs(dda[...,0][hit]-hdda[...,0][hit])
        max_error=float(errors.max()) if len(errors) else 0.0
        tolerance=max(2e-4,cell*0.002)
        if mismatch or max_error>tolerance or np.any(hdda[...,3]):
            np.save(out/'dda-debug.npy',dda);np.save(out/'hdda-debug.npy',hdda)
            raise AssertionError(f'HDDA/absolute-DDA mismatch: hits={mismatch}, max depth delta={max_error}, tolerance={tolerance}')
        original=pixels['dda'];original_hit=original[...,2]>0;shared=hit&original_hit
        original_delta=np.abs(original[...,0][shared]-hdda[...,0][shared])
        hdda_validation=dict(reference='Untimed DDA with absolute boundary times',hit_mismatch_count=mismatch,
            depth_delta_max=max_error,depth_tolerance=tolerance,exhausted_rays=0,
            original_dda_hit_mismatch_count=int(np.count_nonzero(original_hit!=hit)),
            original_dda_depth_delta_max=float(original_delta.max()) if len(original_delta) else 0.,
            original_dda_depth_delta_median=float(np.median(original_delta)) if len(original_delta) else 0.,
            original_dda_depth_delta_p95=float(np.percentile(original_delta,95)) if len(original_delta) else 0.,
            original_dda_depth_delta_over_one_cell_count=int(np.count_nonzero(original_delta>cell)),
            original_dda_depth_delta_over_tolerance_count=int(np.count_nonzero(original_delta>tolerance)))
    packed_validation=None
    if a.include_packed_hdda:
        pixel=pixels['hdda-packed'];control=pixels['hdda'];hit=control[...,2]>0
        mismatch=int(np.count_nonzero(hit!=(pixel[...,2]>0)))
        errors=np.abs(pixel[...,0][hit]-control[...,0][hit]);maximum=float(errors.max()) if len(errors) else 0.
        if mismatch or maximum>max(2e-4,cell*.002) or np.any(pixel[...,3]):
            np.save(out/'packed-debug.npy',pixel);np.save(out/'control-debug.npy',control)
            raise AssertionError(f'Packed/original HDDA mismatch: hit={mismatch}, max depth={maximum}')
        packed_validation=dict(reference='Original HDDA, independently checked against absolute-time DDA',
            hit_mismatch_count=mismatch,depth_delta_max=maximum,exhausted_rays=0)
    # Exact identity check against the original, unmodified Godot-style shader.
    if not a.dda_only:
        original=Path(__file__).with_name('trace_godot.wgsl').read_text()
        original=specialize_shader(original,constants)
        pipeline=device.create_compute_pipeline(layout='auto',compute={'module':device.create_shader_module(code=original),'entry_point':'main'})
        original_group=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[
            {'binding':0,'resource':texture.create_view()}, {'binding':1,'resource':{'buffer':modes[0]['result']}},
            {'binding':2,'resource':sampler}])
        encoder=device.create_command_encoder();dispatch(encoder,pipeline,original_group);device.queue.submit([encoder.finish()])
        old=np.frombuffer(device.queue.read_buffer(modes[0]['result']),np.float32).reshape(a.height,a.width,4)
        if not np.array_equal(old[...,:3],pixels[modes[0]['name']][...,:3]):
            raise AssertionError('omega=1 fixed-threshold control differs from the original Godot-style tracer')
    # Independent primary ray intersection reference against original triangles.
    scene=o3d.t.geometry.RaycastingScene();scene.add_triangles(o3d.core.Tensor(vertices),o3d.core.Tensor(faces))
    origin=np.array(camera['position']);forward=np.array(camera['target'])-origin;forward/=np.linalg.norm(forward)
    right=np.cross(forward,camera['up']);right/=np.linalg.norm(right);up=np.cross(right,forward)
    tan_half=camera['frameHeight']/(2*camera['focalLength'])
    xx,yy=np.meshgrid((np.arange(a.width)+.5)/a.width*2-1,(np.arange(a.height)+.5)/a.height*2-1)
    directions=forward+xx[...,None]*right*(a.width/a.height)*tan_half-yy[...,None]*up*tan_half
    directions/=np.linalg.norm(directions,axis=-1,keepdims=True)
    rays=np.concatenate((np.broadcast_to(origin,directions.shape),directions),axis=-1).astype(np.float32)
    reference=scene.cast_rays(o3d.core.Tensor(rays))['t_hit'].numpy();refhit=np.isfinite(reference)
    display_range=40 if a.scene=='sponza' else float(np.ptp(vertices,axis=0).max())
    Image.fromarray((np.where(refhit,np.clip(reference/display_range,0,1),0)*255).astype(np.uint8)).save(out/'triangle-reference-depth.png')
    rows=[]
    for m in modes:
        pixel=pixels[m['name']];hit=pixel[...,2]>0;both=hit&refhit
        baseline=pixels['dda' if a.dda_only else ('screen-omega-1.0' if m['screen'] else 'fixed-omega-1.0')]
        bhit=baseline[...,2]>0;shared=hit&bhit
        depth_delta=np.abs(pixel[...,0][shared]-baseline[...,0][shared])
        error=np.abs(pixel[...,0][both]-reference[both])
        flags=pixel[...,3].astype(np.uint32)
        if not m['screen'] and m['omega']==1.0:
            flags <<= 1  # Original shader's w contains only exhaustion.
        row=dict(name=m['name'],omega=m['omega'],criterion='screen' if m['screen'] else 'fixed',gpu_ms_median=float(np.median(m['times'])),gpu_ms_p95=float(np.percentile(m['times'],95)),gpu_ms_samples=m['times'],steps_mean=float(pixel[...,1].mean()),steps_p95=float(np.percentile(pixel[...,1],95)),fallback_ray_fraction=float(((flags&1)!=0).mean()),unconverged_fraction=float(((flags&2)!=0).mean()),hit_disagreement_vs_control=float((hit!=bhit).mean()),lost_hit_fraction_vs_control=float((bhit&~hit).mean()),gained_hit_fraction_vs_control=float((hit&~bhit).mean()),depth_delta_vs_control_median=float(np.median(depth_delta)),depth_delta_vs_control_p95=float(np.percentile(depth_delta,95)),depth_delta_over_one_cell_fraction=float((depth_delta>cell).mean()),triangle_hit_disagreement=float((hit!=refhit).mean()),triangle_depth_error_median=float(np.median(error)),triangle_depth_error_p95=float(np.percentile(error,95)))
        rows.append(row)
        np.save(out/f'{m["name"]}.npy',pixel)
        Image.fromarray((np.where(hit,np.clip(pixel[...,0]/display_range,0,1),0)*255).astype(np.uint8)).save(out/f'{m["name"]}-depth.png')
        Image.fromarray(((hit!=bhit)*255).astype(np.uint8)).save(out/f'{m["name"]}-hit-difference.png')
        print({k:v for k,v in row.items() if k!='gpu_ms_samples'},flush=True)
    for row in rows:
        control=next(r for r in rows if r['name']=='dda') if a.dda_only else next(r for r in rows if r['criterion']==row['criterion'] and r['omega']==1.0)
        row['speedup_vs_control']=control['gpu_ms_median']/row['gpu_ms_median']
        row['time_reduction_percent']=100*(1-row['gpu_ms_median']/control['gpu_ms_median'])
        row['step_reduction_percent']=100*(1-row['steps_mean']/control['steps_mean'])
    report=dict(adapter=dict(adapter.info),asset=str(asset),asset_hash=hashlib.sha256(vertices.tobytes()+faces.tobytes()).hexdigest(),resolution=a.resolution,dimensions=dims.tolist(),cell_world=cell,image_size=[a.width,a.height],warmup_rounds=a.warmup,measured_rounds=a.frames,mode_order='seeded random permutation each round',generation=generation,field_shared=True,original_baseline_identity_check=True,paper='Keinert et al. Enhanced Sphere Tracing, STAG 2014, Section 3.1 / Listing 2',screen_pixel_radius=(12/18)/a.height,rows=rows,limitations=['R8/JFA field is not a guaranteed conservative signed distance bound','Fixed-threshold group isolates Section 3.1; screen group additionally uses Section 3.2, forceHit=false','Primary rays only; no secondary-ray offset or convex-object optimization','512-iteration cap and existing grid-boundary termination are retained'])
    report.update(scene=a.scene,camera=camera,scene_loading=scene_meta,screen_pixel_radius=tan_half/a.height,depth_display_range=display_range,padding_cells=a.padding_cells)
    report.update(grid_classification='world_cell_size' if a.cell_size is not None else 'legacy_longest_axis_cells',
                  scene_bounds=[vertices.min(axis=0).tolist(),vertices.max(axis=0).tolist()],
                  field_bounds=[lo.tolist(),hi.tolist()],covers_scene_aabb=covers,
                  resolution=None if a.cell_size is not None else a.resolution,field_mib=int(np.prod(dims))/2**20)
    report['original_baseline_identity_check']=None if a.dda_only else True
    if a.include_dda:
        report.update(dda_only=a.dda_only,dda_uses_shared_occupancy=True,dda_occupancy_bytes=occupancy_info['bytes'],
            dda_occupancy_bitset=occupancy_info['bitset'],dda_max_voxel_visits=int(dims.sum())+3,
            dda_generation_gpu_ms=generation['generation_timings']['voxelization_total_gpu_ms']['median'],
            dda_geometry='Union of occupied voxel boxes; first occupied voxel entry; no SDF interpolation',
            dda_volume_bounds=[(lo-.5*cell).tolist(),(hi+.5*cell).tolist()])
    if a.dda_only:
        report['field_mib']=0
        report['paper']='Amanatides & Woo 1987; tied-axis traversal follows Falcor SDFSBS'
        report['limitations']=['First occupied voxel box hit, not original triangle geometry',
            'No JFA, SDF sampling, hierarchy or empty-space skipping','Primary rays only']
    if a.include_hdda:
        report.update(hdda_hierarchy=hierarchy_report,hdda_vs_dda_validation=hdda_validation,
            hdda_generation_gpu_ms=report['dda_generation_gpu_ms']+hierarchy_report['gpu_ms_median'],
            hdda_generation_timing='Sum of separately measured voxelization and hierarchy GPU medians; excludes allocation, compilation and readback',
            hdda_step_metric='Hierarchy node occupancy lookups, including descents; not equivalent to DDA voxel visits',
            hdda_port='NanoVDB HDDA traversal ideas adapted to a dense occupancy OR pyramid, not the VDB tree layout')
        report['limitations']=['Dense binary occupancy hierarchy adapted from HDDA concepts; not the NanoVDB sparse tree or native CUDA implementation',
            'DDA/HDDA hit occupied voxel boxes; SDF hits the interpolated approximate surface',
            'SDF cap: 512; DDA cap: NX+NY+NZ+3; HDDA node lookup cap: 8*(NX+NY+NZ+3)',
            'Original incremental DDA can differ at near-tangent edges; separate absolute-time DDA is used for validation',
            'Primary rays only; no materials, alpha test, shadows or GI']
    if a.include_packed_hdda:
        report.update(hdda_packed=packed_report,hdda_packed_validation=packed_validation,
            hdda_packed_generation_gpu_ms=report['dda_generation_gpu_ms']+packed_report['gpu_ms_median'])
        old=next(r for r in rows if r['name']=='hdda');new=next(r for r in rows if r['name']=='hdda-packed')
        new.update(speedup_vs_hdda=old['gpu_ms_median']/new['gpu_ms_median'],
            time_reduction_vs_hdda_percent=100*(1-new['gpu_ms_median']/old['gpu_ms_median']))
        report['limitations'].append('Packed variant uses float stepping; no Godot fixed-point approximation or temporal hit caching')
    (out/'comparison.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':main()
