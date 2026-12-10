"""Shared finite-ceiling fixture for temporal accumulation regressions."""
from pathlib import Path
from textwrap import dedent

def write_noise_scene(target):
    ROOT=Path(__file__).resolve().parents[2]
    text=(ROOT/'tests/ddgi/screen_probe_adaptive_smoke.py').read_text().split("write_text('''",1)[1].split("''', encoding=",1)[0]
    text=text.replace('float3(.04, 1, 8)','float3(80, 1, 80)')
    old="""sceneBuilder.addMeshInstance(sceneBuilder.addNode('Enclosure'),
        sceneBuilder.addTriangleMesh(inward, emitter))"""
    new="""black=StandardMaterial('Black')
    black.baseColor=float4(0,0,0,1)
    black.metallic=1.
    black.roughness=0.
    black.doubleSided=True
    ceiling,walls=TriangleMesh(),TriangleMesh()
    vertices,indices=inward.vertices,inward.indices
    for i in range(0,len(indices),3):
        triangle=[vertices[indices[i+j]] for j in range(3)]
        target=ceiling if triangle[0].normal.y < -.5 else walls
        base=len(target.vertices)
        for v in triangle: target.addVertex(v.position,v.normal,v.texCoord)
        target.addTriangle(base,base+1,base+2)
    for name,mesh,material in [('Ceiling',ceiling,emitter),('Walls',walls,black)]:
        sceneBuilder.addMeshInstance(sceneBuilder.addNode(name),sceneBuilder.addTriangleMesh(mesh,material))"""
    # Strip the function's indentation from the embedded top-level scene code.
    old=dedent('    '+old)
    new=dedent('    '+new)
    assert old in text
    Path(target).write_text(text.replace(old,new),encoding='utf-8')
