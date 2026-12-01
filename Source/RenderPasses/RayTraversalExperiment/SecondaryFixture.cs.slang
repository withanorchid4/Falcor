import Scene.Scene;
import Scene.Camera.Camera;
import Scene.Camera.CameraData;
cbuffer FixtureCB { CameraData cameraData; uint2 frameDim; uint seed; float offset; };
RWStructuredBuffer<float4> fixture;
RWStructuredBuffer<float4> rays;
uint hash32(uint x){x^=x>>16;x*=0x7feb352du;x^=x>>15;x*=0x846ca68bu;return x^(x>>16);}
void trace(float3 o,float3 d,float tmax,out float t,out uint hit,out uint3 ids){
 RayDesc r;r.Origin=o;r.Direction=d;r.TMin=.0001;r.TMax=tmax;
 RayQuery<RAY_FLAG_FORCE_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> q;q.TraceRayInline(gScene.rtAccel,RAY_FLAG_NONE,0xff,r);while(q.Proceed()){}
 hit=q.CommittedStatus()==COMMITTED_TRIANGLE_HIT;t=hit?q.CommittedRayT():0;ids=hit?uint3(q.CommittedInstanceID(),q.CommittedGeometryIndex(),q.CommittedPrimitiveIndex()):uint3(0xffffffffu);
}
[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID){
 if(any(id.xy>=frameDim))return;uint i=id.y*frameDim.x+id.x;uint b=i*16;
 for(uint j=0;j<16;j++)fixture[b+j]=float4(0);
 for(uint j=0;j<3;j++)rays[i*3+j]=float4(0);
 Camera camera;camera.data=cameraData;Ray r=camera.computeRayPinhole(id.xy,frameDim,false);r.tMin=0;r.tMax=10000;
 RayQuery<RAY_FLAG_FORCE_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> q;q.TraceRayInline(gScene.rtAccel,RAY_FLAG_NONE,0xff,r.toRayDesc());while(q.Proceed()){}
 if(q.CommittedStatus()!=COMMITTED_TRIANGLE_HIT)return;
 uint3 ids=uint3(q.CommittedInstanceID(),q.CommittedGeometryIndex(),q.CommittedPrimitiveIndex());GeometryInstanceID inst=GeometryInstanceID(ids.x,ids.y);float2 bary=q.CommittedTriangleBarycentrics();
 StaticVertexData v[3];gScene.getVertexData(inst,ids.z,float3(1-bary.x-bary.y,bary),v);float4x4 world=gScene.getWorldMatrix(inst);
 float3 a=mul(world,float4(v[0].position,1)).xyz,c=mul(world,float4(v[1].position,1)).xyz,e=mul(world,float4(v[2].position,1)).xyz;
 float3 n=cross(c-a,e-a);bool valid=all(isfinite(n))&&dot(n,n)>1e-20;n=valid?normalize(n):float3(0,1,0);if(dot(n,r.dir)>0)n=-n;
 float3 surface=r.origin+r.dir*q.CommittedRayT();
 float u=float(hash32(i^seed^0x53554331u)&0xffffffu)/16777216.0;float phi=6.28318530718*float(hash32(i^seed^0x53554332u)&0xffffffu)/16777216.0;
 float3 tangent=normalize(cross(abs(n.z)<.99?float3(0,0,1):float3(0,1,0),n));float3 d=normalize(tangent*(sqrt(u)*cos(phi))+cross(n,tangent)*(sqrt(u)*sin(phi))+n*sqrt(1-u));float3 origin=surface+n*offset;
 float et,ot,st;uint eh,oh,sh;uint3 ei,oi,si;
 trace(surface,n,max(.0001,offset+.0001),et,eh,ei);trace(surface,d,10000,ot,oh,oi);trace(origin,d,10000,st,sh,si);
 bool onear=oh!=0&&ot<=.7,snear=sh!=0&&st<=.7;
 float3 op=surface+d*ot,sp=origin+d*st;
 bool changed=onear!=snear || (onear&&snear&&(any(oi!=si)||length(op-sp)>.02));
 uint flags=(valid?0u:1u)|(eh!=0?2u:0u)|(changed?4u:0u);
 fixture[b]=float4(surface,1);fixture[b+1]=float4(n,valid?1:0);fixture[b+2]=float4(d,offset);fixture[b+3]=float4(r.dir,0);fixture[b+4]=asfloat(uint4(ids,0));fixture[b+5]=float4(bary,0,0);
 fixture[b+6]=float4(et,eh,0,0);fixture[b+7]=asfloat(uint4(ei,0));fixture[b+8]=float4(ot,oh,0,0);fixture[b+9]=asfloat(uint4(oi,0));fixture[b+10]=float4(st,sh,0,0);fixture[b+11]=asfloat(uint4(si,0));fixture[b+12]=float4(op,0);fixture[b+13]=float4(sp,0);fixture[b+14]=asfloat(uint4(flags,0,0,0));
 rays[i*3]=float4(origin,1);rays[i*3+1]=float4(d,.0001);rays[i*3+2]=float4(10000,0,0,0);
}
