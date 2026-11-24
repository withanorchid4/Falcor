"""GPU analytic-sphere check of the same enhanced loop, without JFA/R8 errors."""
import json
from pathlib import Path
import numpy as np
import wgpu
from compare_enhanced import build_shader


def main():
    adapter=next(x for x in wgpu.gpu.enumerate_adapters_sync() if '5070' in str(x.info))
    device=adapter.request_device_sync()
    width,height=192,108
    constants=dict(NX=31,NY=31,NZ=31,WIDTH=width,HEIGHT=height,CELL='1.0',LO='-15.0,-15.0,-15.0')
    forward=np.array([17.,.9,0]);forward/=np.linalg.norm(forward)
    right=np.cross(forward,[0,1,0]);right/=np.linalg.norm(right);up=np.cross(right,forward)
    xx,yy=np.meshgrid((np.arange(width)+.5)/width*2-1,(np.arange(height)+.5)/height*2-1)
    directions=forward+xx[...,None]*right*(width/height)*(12/18)-yy[...,None]*up*(12/18)
    directions/=np.linalg.norm(directions,axis=-1,keepdims=True)
    origin=np.array([-9.,1.6,0]);center=np.array([0,1.6,0]);oc=origin-center
    along=np.sum(directions*oc,axis=-1)
    discriminant=along**2-(np.dot(oc,oc)-4)
    exact=discriminant>=0
    nearest=np.linalg.norm(oc-directions*along[...,None],axis=-1)-2
    rows=[]
    for screen in (False,True):
        for omega in (1.0,1.1,1.2,1.4,1.6):
            shader=build_shader(constants,omega,screen)
            begin=shader.index('fn distance_cells(');end=shader.index('@compute',begin)
            shader=shader[:begin]+'''fn distance_cells(p:vec3<f32>)->f32 {
return length(p-vec3<f32>(0.0,1.6,0.0))-2.0;
}
'''+shader[end:]
            pipeline=device.create_compute_pipeline(layout='auto',compute={'module':device.create_shader_module(code=shader),'entry_point':'main'})
            result=device.create_buffer(size=width*height*16,usage=wgpu.BufferUsage.STORAGE|wgpu.BufferUsage.COPY_SRC)
            bindings=device.create_bind_group(layout=pipeline.get_bind_group_layout(0),entries=[{'binding':1,'resource':{'buffer':result}}])
            encoder=device.create_command_encoder();compute=encoder.begin_compute_pass()
            compute.set_pipeline(pipeline);compute.set_bind_group(0,bindings);compute.dispatch_workgroups((width+7)//8,(height+7)//8);compute.end()
            device.queue.submit([encoder.finish()])
            pixel=np.frombuffer(device.queue.read_buffer(result),np.float32).reshape(height,width,4)
            hit=pixel[...,2]>0
            points=origin+directions*pixel[...,0,None]
            residual=np.linalg.norm(points-center,axis=-1)-2
            tolerance=pixel[...,0]*(12/18)/height if screen else np.full_like(xx,.05)
            assert np.all(hit[exact]), 'Missed an analytic ray/sphere intersection'
            assert np.all(nearest[hit]<=tolerance[hit]+1e-4), 'False hit outside allowed surface tolerance'
            assert np.all(residual[hit]>=-1e-4), 'Accepted an unsafe overstep into the analytic sphere'
            assert np.all(residual[hit]<=tolerance[hit]+1e-4), 'Hit residual exceeds termination criterion'
            flags=pixel[...,3].astype(np.uint32)
            if not screen and omega==1.0: flags<<=1
            assert not np.any(flags&2), 'Analytic-sphere rays exhausted iteration budget'
            rows.append(dict(screen=screen,omega=omega,hit_rays=int(hit.sum()),mean_steps=float(pixel[...,1].mean()),fallback_rays=int(((flags&1)!=0).sum()),max_hit_residual=float(residual[hit].max())))
    path=Path(__file__).resolve().parents[2]/'build/sdf-enhanced-comparison/analytic-validation.json'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(dict(passed=True,rays_per_mode=width*height,modes=rows),indent=2))
    print(f'Passed 10 analytic GPU cases, {width*height} rays each. Results: {path}')


if __name__=='__main__':main()
