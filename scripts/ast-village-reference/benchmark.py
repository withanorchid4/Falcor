"""Isolated procedural village benchmark; does not load/modify the Falcor plugin.

Upstream scene: Csabix/SDF-Rendering-Engine, 26f0621734d318b10ebb8414c6806f8d5cffcf4b.
Depth reference is independent float64 Boolean ray/primitive interval intersection.
All times are WGPU timestamp-query dispatch times, not Falcor traceMs.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time

os.environ.setdefault('WGPU_BACKEND_TYPE', 'D3D12')
import numpy as np
from PIL import Image
import wgpu

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VIEWS = {
    'overview': ([95,-125,105], [0,0,0], 50),
    'low': ([55,-90,45], [0,0,0], 40),
}
ALGORITHMS = {'st': (0,0), 'w1.2': (1,0), 'ast0.8': (2,.8), 'ast0.95': (2,.95), 'ast0': (2,0)}
TMAX = 2000.


def houses():
    # Keep the author's literal 3.14, radius, circle offset, and j/i ordering.
    result = []
    for j in range(6):
        n = 2*j+2
        for i in range(n):
            a = 2*3.14*i/n+j
            result.append([np.cos(a)*10*(j+2),np.sin(a)*10*(j+2),0,0])
    return np.asarray(result, np.float32)


def camera(view, width, height):
    position, target, fov = VIEWS[view]
    origin = np.asarray(position, np.float64)
    forward = np.asarray(target, np.float64)-origin
    forward /= np.linalg.norm(forward)
    right = np.cross(forward,[0,0,1]); right /= np.linalg.norm(right)
    up = np.cross(right,forward)
    x,y = np.meshgrid((np.arange(width)+.5)/width*2-1,1-(np.arange(height)+.5)/height*2)
    scale = np.tan(np.deg2rad(fov*.5))
    directions = forward + x[...,None]*right*(width/height)*scale + y[...,None]*up*scale
    directions /= np.linalg.norm(directions,axis=-1,keepdims=True)
    rays = np.zeros((height*width,2,4),np.float32)
    rays[:,0,:3] = origin
    rays[:,1,:3] = directions.reshape(-1,3)
    return rays


def box_interval(o,d,center,extent):
    # Handles zero direction without 0/0 at slab boundaries.
    low = np.full_like(d,-np.inf); high = np.full_like(d,np.inf)
    np.divide(np.asarray(center)-extent-o,d,out=low,where=d!=0)
    np.divide(np.asarray(center)+extent-o,d,out=high,where=d!=0)
    near = np.minimum(low,high).max(axis=1)
    far = np.maximum(low,high).min(axis=1)
    invalid = ((d==0)&((o<np.asarray(center)-extent)|(o>np.asarray(center)+extent))).any(axis=1)
    near[invalid] = np.inf; far[invalid] = -np.inf
    return near,far


def exact_reference(rays, positions):
    """Intersect Boolean solids using intervals; never calls the distance function."""
    origin = rays[:,0,:3].astype(np.float64)
    d = rays[:,1,:3].astype(np.float64)
    ground = np.full(len(rays),np.inf)
    np.divide(-origin[:,2],d[:,2],out=ground,where=d[:,2]!=0)
    depth = np.where(ground>=0,ground,np.inf)
    specs = [([0,0,2],[5,4,2.5]),([0,0,2],[4,3,2]),
             ([-4.5,-.5,2],[1,1,2]),([-2,0,2.8],[.7,10,1]),([2,0,2.8],[.7,10,1])]
    for position in positions:
        o = origin-position[:3]
        intervals = [box_interval(o,d,np.asarray(c),np.asarray(e)) for c,e in specs]
        outer_lo,outer_hi = intervals[0]
        # Wall entry is either outer entry or the exit of one of its four holes.
        for candidate in [outer_lo]+[b for a,b in intervals[1:]]:
            valid = (candidate>=0)&(candidate>=outer_lo)&(candidate<=outer_hi)&np.isfinite(candidate)
            for hole_lo,hole_hi in intervals[1:]:
                valid &= ~((candidate>=hole_lo)&(candidate<hole_hi))
            depth = np.minimum(depth,np.where(valid,candidate,np.inf))
        oc = o-np.array([0,0,4.5])
        aa = (d*d).sum(axis=1); bb = (oc*d).sum(axis=1); cc = (oc*oc).sum(axis=1)-36
        disc = bb*bb-aa*cc
        root = np.sqrt(np.maximum(disc,0))
        lo = (-bb-root)/aa; hi = (-bb+root)/aa
        cut = np.zeros(len(rays))
        np.divide(4.5-o[:,2],d[:,2],out=cut,where=d[:,2]!=0)
        lo = np.where(d[:,2]>0,np.maximum(lo,cut),lo)
        hi = np.where(d[:,2]<0,np.minimum(hi,cut),hi)
        parallel_outside = (d[:,2]==0)&(o[:,2]<4.5)
        valid = (disc>=0)&(hi>=np.maximum(lo,0))&~parallel_outside
        depth = np.minimum(depth,np.where(valid,np.maximum(lo,0),np.inf))
    return np.where(depth<TMAX,depth,np.inf)


def cpu_sdf(points,positions):
    def box(p,size):
        q = np.abs(p)-size
        return np.minimum(q.max(axis=1),0)+np.linalg.norm(np.maximum(q,0),axis=1)
    result = np.full(len(points),10000.)
    for position in positions:
        p = points-position[:3]
        outer=box(p+[0,0,-2],[5,4,2.5]); inner=box(p+[0,0,-2],[4,3,2])
        door=box(p+[4.5,.5,-2],[1,1,2])
        windows=np.minimum(box(p+[2,0,-2.8],[.7,10,1]),box(p+[-2,0,-2.8],[.7,10,1]))
        walls=np.maximum.reduce([outer,-inner,-door,-windows])
        p1=p+[0,0,-4.5]
        roof=np.maximum(np.linalg.norm(p1,axis=1)-6,-p1[:,2])
        result=np.minimum(result,np.minimum(np.minimum(walls,roof),p[:,2]))
    return result


def quality(pixels,reference):
    hit=pixels[:,2]==1; refhit=np.isfinite(reference); both=hit&refhit
    errors=np.abs(pixels[both,0]-reference[both])
    return dict(hit_fraction=float(hit.mean()),reference_hit_fraction=float(refhit.mean()),
        false_negative=int((~hit&refhit).sum()),false_positive=int((hit&~refhit).sum()),
        budget=int((pixels[:,2]==-1).sum()),nonfinite=int((pixels[:,2]==-2).sum()),
        depth_abs_p50=float(np.median(errors)) if len(errors) else None,
        depth_abs_p95=float(np.percentile(errors,95)) if len(errors) else None,
        depth_abs_p99=float(np.percentile(errors,99)) if len(errors) else None,
        depth_abs_max=float(errors.max()) if len(errors) else None,
        depth_error_over_0_1=int((errors>.1).sum()),depth_error_over_1=int((errors>1).sum()),
        samples_mean=float(pixels[:,1].mean()),retries_mean=float(pixels[:,3].mean()),
        rays_ever_retry_fraction=float((pixels[:,3]>0).mean()))


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--width',type=int,default=1920); p.add_argument('--height',type=int,default=1080)
    p.add_argument('--view',choices=VIEWS,default='overview')
    p.add_argument('--eps',type=float,default=.001)
    p.add_argument('--frames',type=int,default=30); p.add_argument('--warmup',type=int,default=8)
    p.add_argument('--seed',type=int,default=1204)
    p.add_argument('--qa-only',action='store_true')
    p.add_argument('--reference-cache',type=Path)
    args=p.parse_args(); args.out.mkdir(parents=True,exist_ok=True)
    if min(args.width,args.height,args.frames)<=0 or args.eps<=0: p.error('positive values required')
    positions=houses(); rays=camera(args.view,args.width,args.height)
    started=time.perf_counter()
    input_hash=hashlib.sha256(rays.tobytes()+positions.tobytes()).hexdigest()
    reference=None
    if args.reference_cache and args.reference_cache.exists():
        cache=np.load(args.reference_cache)
        if str(cache['input_hash'])!=input_hash: raise ValueError('reference cache inputs differ')
        reference=cache['reference']
    reference_reused=reference is not None
    if reference is None:
        reference=exact_reference(rays,positions)
        if args.reference_cache:
            args.reference_cache.parent.mkdir(parents=True,exist_ok=True)
            np.savez(args.reference_cache,reference=reference,input_hash=input_hash)
    ref_seconds=time.perf_counter()-started
    print(f'reference ready: {args.view} {args.width}x{args.height}, {ref_seconds:.2f}s, reused={reference_reused}',flush=True)
    np.save(args.out/'rays.npy',rays); np.save(args.out/'reference.npy',reference)
    adapter=next((a for a in wgpu.gpu.enumerate_adapters_sync()
                  if '5070' in str(a.info) and a.info['backend_type']=='D3D12'),None)
    if adapter is None: raise RuntimeError('RTX 5070 not found')
    size=max(rays.nbytes,len(rays)*16)
    device=adapter.request_device_sync(required_features=['timestamp-query'],required_limits={
        'max-storage-buffer-binding-size':size,'max-buffer-size':size})
    rb=device.create_buffer_with_data(data=rays,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_DST)
    hb=device.create_buffer_with_data(data=positions,usage=wgpu.BufferUsage.STORAGE)
    result=device.create_buffer(size=len(rays)*16,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
    queries=device.create_query_set(type='timestamp',count=2)
    times=device.create_buffer(size=16,usage=wgpu.BufferUsage.QUERY_RESOLVE|wgpu.BufferUsage.COPY_SRC)
    source=(HERE/'village.wgsl').read_text()
    pipelines={}; bindings={}
    build_start=time.perf_counter()
    definitions=ALGORITHMS.copy()
    if args.qa_only: definitions['field-qa']=(9,0)
    for name,(algorithm,weight) in definitions.items():
        code=source.replace('$ALGORITHM',str(algorithm)+'u').replace('$EPS',repr(args.eps)).replace('$WEIGHT',repr(float(weight)))
        module=device.create_shader_module(code=code)
        pipeline=device.create_compute_pipeline(layout='auto',compute={'module':module,'entry_point':'main'})
        pipelines[name]=pipeline
        bindings[name]=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[
            {'binding':0,'resource':{'buffer':rb}}, {'binding':1,'resource':{'buffer':result}},
            {'binding':2,'resource':{'buffer':hb}}])
    compile_seconds=time.perf_counter()-build_start
    def dispatch(name,timed=True):
        encoder=device.create_command_encoder()
        kwargs={'timestamp_writes':{'query_set':queries,'beginning_of_pass_write_index':0,'end_of_pass_write_index':1}} if timed else {}
        compute=encoder.begin_compute_pass(**kwargs)
        compute.set_pipeline(pipelines[name]); compute.set_bind_group(0,bindings[name])
        compute.dispatch_workgroups((len(rays)+63)//64); compute.end()
        if timed: encoder.resolve_query_set(queries,0,2,times,0)
        device.queue.submit([encoder.finish()])
        if timed:
            ticks=np.frombuffer(device.queue.read_buffer(times),np.uint64)
            return (int(ticks[1])-int(ticks[0]))/1e6
    qa={}
    if args.qa_only:
        rng=np.random.default_rng(20261204)
        points=rng.uniform([-85,-85,-1],[85,85,15],(len(rays),3)).astype(np.float32)
        special=np.array([[20,0,0],[20,0,2],[25,0,2],[20,0,10.5],[0,0,0],[0,0,5]],np.float32)
        points[:len(special)]=special
        point_rays=rays.copy(); point_rays[:,0,:3]=points
        device.queue.write_buffer(rb,0,point_rays)
        dispatch('field-qa')
        actual=np.frombuffer(device.queue.read_buffer(result),np.float32).reshape(-1,4)[:,0]
        expected=cpu_sdf(points,positions)
        qa['sdf_cpu_gpu_max_abs']=float(np.abs(actual-expected).max())
        if qa['sdf_cpu_gpu_max_abs']>5e-5: raise AssertionError(qa)
        device.queue.write_buffer(rb,0,rays)
        finite=np.isfinite(reference)
        residual=cpu_sdf(rays[finite,0,:3].astype(float)+rays[finite,1,:3]*reference[finite,None],positions)
        qa['analytic_reference_surface_residual_max']=float(np.abs(residual).max())
        if qa['analytic_reference_surface_residual_max']>1e-8: raise AssertionError(qa)
    names=list(ALGORITHMS)
    durations={name:[] for name in names}; rng=np.random.default_rng(args.seed)
    for frame in range(args.warmup+args.frames):
        for name in rng.permutation(names):
            ms=dispatch(name)
            if frame>=args.warmup: durations[name].append(ms)
    stats={}; outputs={}
    for name in names:
        dispatch(name)
        pixels=np.frombuffer(device.queue.read_buffer(result),np.float32).reshape(-1,4).copy()
        outputs[name]=pixels
        np.save(args.out/(name+'.npy'),pixels)
        stats[name]=quality(pixels,reference)
        stats[name].update(ms_median=float(np.median(durations[name])),ms_p95=float(np.percentile(durations[name],95)),ms_samples=durations[name])
        depth=np.where(pixels[:,2]==1,pixels[:,0],0).reshape(args.height,args.width)
        Image.fromarray((np.clip(depth/250,0,1)*255).astype(np.uint8)).save(args.out/(name+'-depth.png'))
    qa['ast_zero_equal_st']=bool(np.array_equal(outputs['st'],outputs['ast0']))
    if not qa['ast_zero_equal_st']: raise AssertionError('AST zero must equal ordinary ST')
    report=dict(adapter=dict(adapter.info),view=args.view,camera=VIEWS[args.view],image_size=[args.width,args.height],
        eps=args.eps,tmax=TMAX,max_samples=2048,house_count=42,seed=args.seed,warmup=args.warmup,frames=args.frames,
        reference='float64 analytic Boolean ray/primitive intervals on identical float32 house translations and rays',
        reference_cpu_seconds=ref_seconds,reference_reused=reference_reused,input_sha256=input_hash,
        shader_pipeline_seconds=compile_seconds,qa=qa,algorithms=stats,
        source_sha256=hashlib.sha256(source.encode()).hexdigest(),
        upstream_commit='26f0621734d318b10ebb8414c6806f8d5cffcf4b',
        limitations=['WGPU D3D12 isolated dispatch, not Falcor timings or original OpenGL application',
            'Author scene variant aprajafalva2; exact paper camera/scene version unconfirmed',
            'Original constant translations precomputed once in float32; same 42-house CSG at every query',
            'Fixed absolute epsilon, no pixel cone, shading, multiresolution or spatial pruning',
            'w1.2 uses existing project permanent-fallback implementation; AST uses paper formula, not older GitHub draft'])
    (args.out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='algorithms'},indent=2),flush=True)
    print(json.dumps({n:{k:v for k,v in s.items() if k!='ms_samples'} for n,s in stats.items()},indent=2),flush=True)


if __name__=='__main__': main()
