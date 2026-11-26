"""Configure the AMD v1.1.4 sample with the existing Sponza and camera.

Writes an isolated glTF descriptor; original scene assets are read only.
"""
import argparse,json,math,os
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
SDK=ROOT/'build/amd-native/FidelityFX-SDK'

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=['gi','direct','trace','trace-only','shaded','normal','diffuse','specular'],default='gi')
    p.add_argument('--export-raw',action='store_true')
    p.add_argument('--skip-gi-update',action='store_true')
    p.add_argument('--float-output',action='store_true')
    p.add_argument('--brick-size',type=float,default=.2)
    p.add_argument('--end-cascade',type=int,default=7)
    p.add_argument('--solve-epsilon',type=float,default=.5)
    a=p.parse_args()
    content=SDK.parent/'content'
    source=ROOT/'media/Sponza/Sponza.gltf';gltf=json.loads(source.read_text())
    for kind in ('buffers','images'):
        for item in gltf.get(kind,[]):
            if item.get('uri') and not item['uri'].startswith('data:'):item['uri']=Path(os.path.relpath((source.parent/item['uri']).resolve(),content.resolve())).as_posix()
    cam=dict(position=[-9,1.6,0],target=[8,2.5,0],up=[0,1,0],focalLength=18,frameHeight=24)
    forward=np.array(cam['target'])-cam['position'];forward/=np.linalg.norm(forward)
    right=np.cross(forward,cam['up']);right/=np.linalg.norm(right);up=np.cross(right,forward)
    transform=np.eye(4);transform[:3,0]=right;transform[:3,1]=up;transform[:3,2]=-forward;transform[:3,3]=cam['position']
    ci=len(gltf.setdefault('cameras',[]));gltf['cameras'].append(dict(name='TraversalCamera',type='perspective',perspective=dict(yfov=2*math.atan(12/18),aspectRatio=1920/1080,znear=.05,zfar=10000)))
    ni=len(gltf['nodes']);gltf['nodes'].append(dict(name='TraversalCamera',camera=ci,matrix=transform.flatten(order='F').tolist()))
    gltf['scenes'][gltf.get('scene',0)]['nodes'].append(ni)
    content=SDK.parent/'content';content.mkdir(exist_ok=True);path=content/'Sponza.gltf';path.write_text(json.dumps(gltf))
    config=json.loads((SDK/'samples/brixelizergi/config/brixelizergiconfig.json').read_text())
    c=config['FidelityFX Brixelizer GI'];c['Presentation']=dict(Width=1920,Height=1080,Vsync=False,Fullscreen=False)
    c['AntiLag2']=False
    c['RenderModuleOverrides']['SkyDomeRenderModule']['Hour']=12
    c['Content'].update(Scenes=[path.resolve().as_posix()],Camera='TraversalCamera',SceneExposure=1.5)
    modes={'gi':0,'direct':0,'trace':1,'trace-only':1,'shaded':1,'normal':1,'diffuse':3,'specular':4}
    c['RenderModuleOverrides']['BrixelizerGIRenderModule']=dict(MeshUnitSize=a.brick_size,OutputMode=modes[a.mode],ExampleOutputType=3 if a.mode=='normal' else 0,EnableGI=a.mode!='direct',StartCascade=0,EndCascade=a.end_cascade,SolveEpsilon=a.solve_epsilon)
    c['RenderModuleOverrides']['BrixelizerGIRenderModule'].update(ExportRaw=a.export_raw,TraceOnly=a.mode=='trace-only',SkipGIUpdate=a.skip_gi_update,FloatExampleOutput=a.float_output)
    (SDK/'bin/configs/brixelizergiconfig.json').write_text(json.dumps(config,indent=2))
    print(json.dumps(dict(scene=str(path),camera=cam,mode=a.mode,brick_world=a.brick_size,finest_sample_spacing=a.brick_size/7)))
if __name__=='__main__':main()
