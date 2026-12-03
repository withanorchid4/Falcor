// SPDX-License-Identifier: MIT. Export precisely the Falcor scene geometry used by the scene AS.
import Scene.Scene;
cbuffer ExportCB { uint triangleCount; uint instanceCount; };
StructuredBuffer<uint4> instanceList;
struct TriangleVertices { float4 a; float4 b; float4 c; };
RWStructuredBuffer<TriangleVertices> geometry;
[numthreads(64,1,1)]
void main(uint3 tid:SV_DispatchThreadID) {
    uint t=tid.x+tid.y*65535u*64u;if(t>=triangleCount)return;
    uint l=0,r=instanceCount;while(l+1<r){uint m=(l+r)/2;if(instanceList[m].y<=t)l=m;else r=m;}
    uint4 desc=instanceList[l];GeometryInstanceID instance=GeometryInstanceID(desc.x);
    uint3 ix=gScene.getIndices(instance,t-desc.y);float4x4 world=gScene.getWorldMatrix(instance);
    TriangleVertices v;
    v.a=float4(mul(world,float4(gScene.getVertex(ix.x).position,1)).xyz,0);
    v.b=float4(mul(world,float4(gScene.getVertex(ix.y).position,1)).xyz,0);
    v.c=float4(mul(world,float4(gScene.getVertex(ix.z).position,1)).xyz,0);
    // Normalize geometric outward orientation using Falcor's actual world front-face convention,
    // including asset CW winding and mirrored transforms, not determinant alone.
    if(gScene.isWorldFrontFaceCW(instance)){float4 tmp=v.b;v.b=v.c;v.c=tmp;}
    geometry[t]=v;
}
