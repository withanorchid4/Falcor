// Standalone opt-in microbenchmark. The exact readonly denseLookup implementation
// is shared by inclusion, not reimplemented. Its ordinary dense entry is never run.
#define main unusedDenseEntry
#include "WorldCacheDenseEvaluate.cs.slang"
#undef main
struct QueryRecord
{
    float4 positionValid;
    float4 faceNormal;
    float4 guideNormal;
    float4 albedo;
};
cbuffer ReplayCB { uint gQueryCount; uint gCopyOnly; };
#if QUERY_GENERATE
RWStructuredBuffer<QueryRecord> gQueryWrite;
[numthreads(8,8,1)]
void generateQueries(uint3 dispatch : SV_DispatchThreadID)
{
    uint2 pixel=dispatch.xy;
    if(any(pixel>=gDim)) return;
    Ray primary=gScene.camera.computeRayPinhole(pixel,gDim,false);
    SceneRayQuery<1> query;
    float hitT;
    HitInfo hit=query.traceRay(primary,hitT);
    for(uint i=0u;i<gSamples;++i)
    {
        QueryRecord record=(QueryRecord)0;
        if(hit.isValid())
        {
            ShadingData a=denseSurface(hit,primary.dir);
            if(denseValid(a))
            {
                let materialA=gScene.materials.getMaterialInstance(a,ExplicitLodTextureSampler(0.f));
                let propertiesA=materialA.getProperties(a);
                float3 direction=denseDirection(propertiesA.guideNormal,denseSample(i));
                if(denseHemisphere(a,propertiesA,direction))
                {
                    float3 origin=computeRayOrigin(a.posW,dot(a.faceN,direction)>=0.f?a.faceN:-a.faceN);
                    HitInfo secondary=query.traceRay(Ray(origin,direction,0.f,FLT_MAX),hitT);
                    if(secondary.isValid())
                    {
                        ShadingData b=denseSurface(secondary,direction);
                        if(denseValid(b))
                        {
                            let materialB=gScene.materials.getMaterialInstance(b,ExplicitLodTextureSampler(0.f));
                            let propertiesB=materialB.getProperties(b);
                            record.positionValid=float4(b.posW,1.f);
                            record.faceNormal=float4(b.getOrientedFaceNormal(),0.f);
                            record.guideNormal=float4(propertiesB.guideNormal,0.f);
                            record.albedo=float4(propertiesB.diffuseReflectionAlbedo,0.f);
                        }
                    }
                }
            }
        }
        gQueryWrite[(pixel.y*gDim.x+pixel.x)*gSamples+i]=record;
    }
}
#else
StructuredBuffer<QueryRecord> gQueryRead;
RWStructuredBuffer<uint4> gReplayOutput;
[numthreads(64,1,1)]
void replayQueries(uint3 dispatch : SV_DispatchThreadID)
{
    uint index=dispatch.x;
    if(index>=gQueryCount) return;
    QueryRecord record=gQueryRead[index];
    if(gCopyOnly!=0u)
    {
        // Read all four record vectors, write the same 16-byte output footprint.
        // This is an IO/control baseline, NOT an exact subtractable lookup cost.
        gReplayOutput[index]=asuint(record.positionValid)^asuint(record.faceNormal)^asuint(record.guideNormal)^asuint(record.albedo);
        return;
    }
    float3 value=0.f;
    bool hit=false;
    if(record.positionValid.w!=0.f)
    {
#if DENSE_CACHE == 2
        float3 normal=record.guideNormal.xyz;
#else
        float3 normal=record.faceNormal.xyz;
#endif
        hit=denseLookup(record.positionValid.xyz,normal,record.albedo.xyz,value);
    }
    gReplayOutput[index]=uint4(asuint(value),hit?1u:0u);
}
#endif
