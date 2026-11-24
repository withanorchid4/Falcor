"""Shared deterministic rays; optional diffuse rays originate on primary voxel hits."""
import numpy as np


def camera_rays(camera,width,height):
    origin=np.asarray(camera['position'],np.float32)
    forward=np.asarray(camera['target'],np.float32)-origin;forward/=np.linalg.norm(forward)
    right=np.cross(forward,np.asarray(camera['up'],np.float32));right/=np.linalg.norm(right)
    up=np.cross(right,forward);fov=camera['frameHeight']/(2*camera['focalLength'])
    x=(np.arange(width,dtype=np.float32)+.5)/width*2-1
    y=(np.arange(height,dtype=np.float32)+.5)/height*2-1
    direction=forward+x[None,:,None]*right*(width/height)*fov-y[:,None,None]*up*fov
    direction/=np.linalg.norm(direction,axis=-1)[...,None]
    return origin,direction.reshape(-1,3)


def diffuse_rays(camera,width,height,primary,lo,cell,seed=2023):
    origin,view=camera_rays(camera,width,height)
    hit=np.flatnonzero(primary.reshape(-1,4)[:,2]>0)
    if not len(hit):raise ValueError('No primary voxel hits for diffuse workload')
    selected=np.resize(hit,width*height)
    positions=origin+view[selected]*primary.reshape(-1,4)[selected,0,None]
    grid=(positions-lo)/cell+.5
    axis=np.argmin(np.abs(grid-np.round(grid)),axis=1)
    normal=np.zeros_like(positions);normal[np.arange(len(axis)),axis]=-np.sign(view[selected][np.arange(len(axis)),axis])
    rng=np.random.default_rng(seed);uv=rng.random((len(axis),2),dtype=np.float32)
    radius=np.sqrt(uv[:,0]);phi=uv[:,1]*(2*np.pi)
    helper=np.zeros_like(normal);helper[:,1]=1;helper[np.abs(normal[:,1])>.9]=[1,0,0]
    tangent=np.cross(helper,normal);tangent/=np.linalg.norm(tangent,axis=1)[:,None]
    bitangent=np.cross(normal,tangent)
    directions=tangent*(radius*np.cos(phi))[:,None]+bitangent*(radius*np.sin(phi))[:,None]+normal*np.sqrt(1-uv[:,0])[:,None]
    rays=np.zeros((len(axis),2,4),np.float32)
    rays[:,0,:3]=positions+normal*(1.5*cell);rays[:,1,:3]=directions
    return rays,dict(method='Cosine-weighted diffuse rays on primary occupied-box hits',seed=seed,
        rays=len(axis),primary_hit_pixels=len(hit),origin_normal_bias_cells=1.5,
        normals='Normal of nearest voxel entry face; not original triangle normals',
        ordering='Primary pixel order; missing primary pixels replaced by cyclic valid hit samples')


def explicit_sdf_shader(code,count):
    begin=code.index('@compute');body=code.index('    let aa=',begin)
    prefix='struct Ray { origin:vec4<f32>, direction:vec4<f32> }\n@group(0) @binding(3) var<storage,read> rays:array<Ray>;\n'
    code=prefix+code[:begin]+'fn trace_ray(origin:vec3<f32>,dir:vec3<f32>)->vec4<f32> {\n'+code[body:]
    code=code.replace('output[id.y*WIDTH+id.x]=','return ')
    code+='\n@compute @workgroup_size(64) fn test_main(@builtin(global_invocation_id) id:vec3<u32>) {\n'
    code+=f'if(id.x>={count}u){{return;}}output[id.x]=trace_ray(rays[id.x].origin.xyz,rays[id.x].direction.xyz);\n}}\n'
    return code
