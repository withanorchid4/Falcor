// Display only: retain source flat face shading; replace checkerboard on true misses.
import Utils.Math.Ray;
import Scene.Scene;
import Scene.RaytracingInline;
Texture2D<float4> gSource;
RWTexture2D<float4> gOutput;
cbuffer CB { uint2 gDim; }
[numthreads(8,8,1)]
void main(uint3 tid:SV_DispatchThreadID)
{
    uint2 p=tid.xy;if(any(p>=gDim))return;
    Ray ray=gScene.camera.computeRayPinhole(p,gDim);
    float hitT=1e30f;
    SceneRayQuery<0> query;
    HitInfo hit=query.traceRay(ray,hitT);
    float3 color=float3(0.035,0.045,0.06);
    if(hit.isValid())
    {
        uint materialID=gScene.getMaterialID(hit.getTriangleHit().instanceID);
        const float3 palette[4]={float3(.85,.29,.13),float3(.16,.60,.86),float3(.77,.76,.35),float3(.53,.34,.79)};
        color=palette[materialID%4]*max(gSource[p].rgb,float3(.12));
    }
    gOutput[p]=float4(color,1);
}
