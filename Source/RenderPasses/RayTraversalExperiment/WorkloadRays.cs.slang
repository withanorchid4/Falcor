// One deterministic cosine hemisphere ray at an actual opaque triangle primary hit.
import Scene.Scene;
import Scene.Camera.Camera;
import Scene.Camera.CameraData;
cbuffer RayCB { CameraData cameraData; uint2 frameDim; };
RWStructuredBuffer<float4> rays;
uint hash32(uint x) { x^=x>>16;x*=0x7feb352du;x^=x>>15;x*=0x846ca68bu;return x^(x>>16); }
[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID) {
 if(any(id.xy>=frameDim))return;
 uint i=id.y*frameDim.x+id.x;Camera camera;camera.data=cameraData;
 Ray r=camera.computeRayPinhole(id.xy,frameDim,false);r.tMin=0;r.tMax=10000;
 RayQuery<RAY_FLAG_FORCE_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> q;
 q.TraceRayInline(gScene.rtAccel,RAY_FLAG_NONE,0xff,r.toRayDesc());while(q.Proceed()){}
 rays[2*i]=float4(0);rays[2*i+1]=float4(0);
 if(q.CommittedStatus()!=COMMITTED_TRIANGLE_HIT)return;
 GeometryInstanceID inst=GeometryInstanceID(q.CommittedInstanceID(),q.CommittedGeometryIndex());
 float2 b=q.CommittedTriangleBarycentrics();
 VertexData v=gScene.getVertexData(inst,q.CommittedPrimitiveIndex(),float3(1-b.x-b.y,b));
 float3 n=normalize(v.normalW);if(dot(n,r.dir)>0)n=-n;
 float u=(hash32(i^1201u)&0xffffffu)/16777216.0;
 float phi=6.28318530718*((hash32(i^0x91aeu)&0xffffffu)/16777216.0);
 float3 tangent=normalize(cross(abs(n.z)<.99?float3(0,0,1):float3(0,1,0),n));
 float3 d=tangent*(sqrt(u)*cos(phi))+cross(n,tangent)*(sqrt(u)*sin(phi))+n*sqrt(1-u);
 rays[2*i]=float4(r.origin+r.dir*q.CommittedRayT()+n*.01,1);
 rays[2*i+1]=float4(normalize(d),0);
}
