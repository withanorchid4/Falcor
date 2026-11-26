// Independent direct-geometry brick-local ROMA. No SDF/JFA/global occupancy.
import Scene.Scene;
cbuffer SnapCB { uint3 dims; float cell; float3 lo; uint triangles; uint instances; uint capacity; uint atlasWidth; uint active; };
struct Vertices { float4 a; float4 b; float4 c; };
struct Basis {float4 right;float4 up;float4 forward;};
StructuredBuffer<uint4> instanceList;
RWStructuredBuffer<Vertices> geometry;
RWStructuredBuffer<uint> heads;
RWStructuredBuffer<uint2> references;
RWStructuredBuffer<uint> counters; // references, overflow, active bricks
RWStructuredBuffer<uint2> bricks;
StructuredBuffer<Basis> bases;
RWTexture2D<uint> masks;
#define B ((dims+5u)/7u)
uint flat(uint3 p){return p.x+B.x*(p.y+B.y*p.z);}
bool separated(float3 axis,float3 a,float3 b,float3 c){float r=dot(abs(axis),float3(.50001));float x=dot(axis,a),y=dot(axis,b),z=dot(axis,c);return min(x,min(y,z))>r||max(x,max(y,z)) < -r;}
bool overlap(float3 center,float3 v0,float3 v1,float3 v2){
 float3 a=v0-center,b=v1-center,c=v2-center;
 if(any(min(a,min(b,c))>float3(.50001))||any(max(a,max(b,c))<float3(-.50001)))return false;
 float3 edges[3]={b-a,c-b,a-c};if(separated(cross(edges[0],edges[1]),a,b,c))return false;
 for(uint e=0;e<3;e++){float3 v=edges[e];if(separated(float3(0,-v.z,v.y),a,b,c)||separated(float3(v.z,0,-v.x),a,b,c)||separated(float3(-v.y,v.x,0),a,b,c))return false;}return true;
}
[numthreads(64,1,1)] void bin(uint3 tid:SV_DispatchThreadID){
 uint t=tid.x+tid.y*65535u*64u;if(t>=triangles)return;
 uint l=0,r=instances;while(l+1<r){uint m=(l+r)/2;if(instanceList[m].y<=t)l=m;else r=m;}
 uint4 desc=instanceList[l];GeometryInstanceID instance=GeometryInstanceID(desc.x);uint3 ix=gScene.getIndices(instance,t-desc.y);float4x4 world=gScene.getWorldMatrix(instance);
 Vertices v;v.a=float4((mul(world,float4(gScene.getVertex(ix.x).position,1)).xyz-lo)/cell,0);v.b=float4((mul(world,float4(gScene.getVertex(ix.y).position,1)).xyz-lo)/cell,0);v.c=float4((mul(world,float4(gScene.getVertex(ix.z).position,1)).xyz-lo)/cell,0);geometry[t]=v;
 float3 a=v.a.xyz/7,b=v.b.xyz/7,c=v.c.xyz/7;
 int3 lower=max(int3(floor(min(a,min(b,c))-.00001)),int3(0)),upper=min(int3(floor(max(a,max(b,c))+.00001)),int3(B)-1);
 for(int z=lower.z;z<=upper.z;z++)for(int y=lower.y;y<=upper.y;y++)for(int x=lower.x;x<=upper.x;x++){
 uint3 p=uint3(x,y,z);if(!overlap(float3(p)+.5,a,b,c))continue;
 uint id;InterlockedAdd(counters[0],1,id);if(id>=capacity){InterlockedOr(counters[1],1);continue;}
 uint previous;InterlockedExchange(heads[flat(p)],id,previous);references[id]=uint2(t,previous);
 }
}
[numthreads(256,1,1)] void compact(uint3 tid:SV_DispatchThreadID){uint i=tid.x+tid.y*65535u*256u;if(i>=B.x*B.y*B.z)return;if(heads[i]==0xffffffffu){bricks[i]=uint2(0xffffffffu,0);return;}uint id;InterlockedAdd(counters[2],1,id);bricks[i]=uint2(id,7u<<(9u)|7u<<12u|7u<<15u);}
float3 project(float3 p,Basis v){return float3(dot(p,v.right.xyz)/v.right.w,dot(p,v.up.xyz)/v.up.w,dot(p,v.forward.xyz)/v.forward.w)+3.5;}
[numthreads(8,8,1)] void fill(uint3 group:SV_GroupID,uint3 lid:SV_GroupThreadID){
 uint i=group.x+group.y*65535u;if(i>=B.x*B.y*B.z)return;uint2 brick=bricks[i];if(brick.x==0xffffffffu)return;
 uint view=group.z;uint3 bc=uint3(i%B.x,(i/B.x)%B.y,i/(B.x*B.y));uint bits=0;
 if(lid.x<7&&lid.y<7){Basis v=bases[view];float3 center=float3(bc*7u)+3.5;uint node=heads[i];uint loops=0;
 while(node!=0xffffffffu&&loops++<capacity){uint2 ref=references[node];Vertices tri=geometry[ref.x];
 float3 polygon[12];float3 temp[12];polygon[0]=tri.a.xyz-center;polygon[1]=tri.b.xyz-center;polygon[2]=tri.c.xyz-center;uint n=3;
 // Clip geometry to the actual brick before view projection. Otherwise portions of
 // a long triangle outside the brick can invent occupancy inside its rotated box.
 for(uint plane=0;plane<6 && n>0;plane++){
     uint axis=plane/2;float signPlane=(plane&1u)==0?1.0:-1.0;uint count=0;
     for(uint j=0;j<n;j++){float3 a=polygon[j],b=polygon[(j+1)%n];float da=3.5-signPlane*a[axis],db=3.5-signPlane*b[axis];
         if(da>=0 && count<12)temp[count++]=a;
         if((da>=0)!=(db>=0) && count<12)temp[count++]=lerp(a,b,da/(da-db));}
     n=count;for(uint j=0;j<n;j++)polygon[j]=temp[j];
 }
 if(n>=3){float3 a=project(polygon[0],v);for(uint j=1;j+1<n;j++){float3 b=project(polygon[j],v),c=project(polygon[j+1],v);for(uint z=0;z<7;z++)if(overlap(float3(lid.xy,z)+.5,a,b,c))bits|=1u<<z;}}
 node=ref.y;}
 }
 uint tile=brick.x*16u+view;uint tiles=atlasWidth/8u;masks[uint2(tile%tiles,tile/tiles)*8u+lid.xy]=bits;
}
