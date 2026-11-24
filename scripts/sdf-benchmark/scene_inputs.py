"""Geometry and fixed-camera inputs for the standalone paired benchmarks."""
import hashlib
import json
from pathlib import Path
import time
import numpy as np
import trimesh

ROOT=Path(__file__).resolve().parents[2]


def load_scene(name):
    started=time.perf_counter()
    if name=='sponza':
        asset=ROOT/'media/Sponza/Sponza.gltf'
        mesh=trimesh.load_scene(asset,process=False).to_mesh()
        camera=dict(position=[-9,1.6,0],target=[8,2.5,0],up=[0,1,0],focalLength=18,frameHeight=24)
        return np.asarray(mesh.vertices,np.float32),np.asarray(mesh.faces,np.uint32),asset,camera,dict(load_seconds=time.perf_counter()-started)
    import assimp_py
    asset=ROOT/'media/ORCA_EmeraldSquare/EmeraldSquare_v4_1/EmeraldSquare_Day.fbx'
    # Snapshot of the supplied daytime camera after Falcor loads the scene and
    # renders frame zero with camera animation disabled; no hand-picked viewpoint.
    camera=dict(position=[-38.37041091918945,1.460394024848938,75.72154235839844],
                target=[-38.36919403076172,1.460439682006836,75.71161651611328],
                up=[-5.565262199525023e-06,0.009999895468354225,4.5325523387873545e-05],
                focalLength=35.0,frameHeight=24.0)
    source_hash=hashlib.sha256(asset.read_bytes()).hexdigest()
    cache=ROOT/'build/sdf-scene-cache/emerald-square'
    cache.mkdir(parents=True,exist_ok=True)
    meta_path=cache/'metadata.json'
    expected=dict(source_hash=source_hash,importer='assimp_py 1.2.0',triangulate=True,transforms='parent @ local, world-space instances, no animation')
    if meta_path.exists() and all(json.loads(meta_path.read_text()).get(k)==v for k,v in expected.items()):
        vertices=np.load(cache/'vertices.npy');faces=np.load(cache/'faces.npy')
        meta=json.loads(meta_path.read_text());meta['cache_hit']=True
    else:
        scene=assimp_py.import_file(str(asset),assimp_py.Process_Triangulate)
        vertices_parts=[];face_parts=[];vertex_count=0;instances=0
        def visit(node,parent):
            nonlocal vertex_count,instances
            world=parent@np.asarray(node.transformation,dtype=np.float64)
            for mesh_index in node.mesh_indices:
                mesh=scene.meshes[mesh_index]
                vertex=np.asarray(mesh.vertices,dtype=np.float32).reshape(-1,3)
                indices=np.asarray(mesh.indices,dtype=np.uint32).reshape(-1,3)
                transformed=(vertex@world[:3,:3].T+world[:3,3]).astype(np.float32)
                vertices_parts.append(transformed);face_parts.append(indices+vertex_count)
                vertex_count+=len(vertex);instances+=1
            for child in node.children: visit(child,world)
        visit(scene.root_node,np.eye(4))
        vertices=np.concatenate(vertices_parts);faces=np.concatenate(face_parts)
        if len(faces)!=10046405:
            raise AssertionError(f'Unexpected Emerald Square triangle count: {len(faces)}')
        np.save(cache/'vertices.npy',vertices);np.save(cache/'faces.npy',faces)
        meta=dict(expected,unique_meshes=scene.num_meshes,mesh_instances=instances,
                  unique_triangles=sum(m.num_faces for m in scene.meshes),triangles=len(faces),cache_hit=False)
        meta_path.write_text(json.dumps(meta,indent=2))
    meta['load_seconds']=time.perf_counter()-started
    meta['world_bounds']=[vertices.min(axis=0).tolist(),vertices.max(axis=0).tolist()]
    print({'scene':name,'geometry':meta,'camera':camera},flush=True)
    return vertices,faces,asset,camera,meta
