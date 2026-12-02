// Native AMD gi1.comp GenerateReservoirs/GenerateMultibounceReservoirs/
// PopulateCells, adapted to Falcor Lambert materials; MIT in LightSampler.
#include "AmdGI12Trace.slang"
cbuffer AmdGI12DispatchCB { uint g_AmdGI12Queue; uint g_AmdGI12GroupSize; };
[numthreads(1,1,1)]
void GenerateQueueDispatch()
{
    uint count=0;
    if(g_AmdGI12Queue==0)
    {
        uint tiles=((g_BufferDimensions.x+15)/16)*((g_BufferDimensions.y+15)/16);
        count=(g_ScreenProbes_ProbeSpawnScanBuffer[tiles-1]+g_ScreenProbes_ProbeSpawnIndexBuffer[tiles-1])*64;
    }
    else if(g_AmdGI12Queue==1) count=g_HashGridCache_VisibilityCountBuffer0[0];
    else if(g_AmdGI12Queue==2) count=g_HashGridCache_VisibilityCountBuffer1[0];
    else if(g_AmdGI12Queue==3) count=g_HashGridCache_VisibilityRayCountBuffer[0];
    else if(g_AmdGI12Queue==4) count=g_HashGridCache_ResolveCountBuffer[0];
    else if(g_AmdGI12Queue==5) count=g_HashGridCache_PreviousPackedTileCountBuffer[0];
    else if(g_AmdGI12Queue==6) count=g_ScreenProbes_ProbeCachedTileListElementCountBuffer[0];
    else count=g_ScreenProbes_EmptyTileCountBuffer[0];
    uint groups=(count+g_AmdGI12GroupSize-1)/g_AmdGI12GroupSize;
    DispatchCommand cmd;
    cmd.num_groups_x=min(groups,65535u); cmd.num_groups_y=max(1u,(groups+65534u)/65535u); cmd.num_groups_z=1; cmd.padding=0;
    g_DispatchCommandBuffer[0]=cmd;
}

void gi12AccumulateCell(uint cell,float3 radiance,bool indirect)
{
    uint4 q=HashGridCache_QuantizeRadiance(radiance);
    // Native zero-radiance samples still increment sample count.
    if(indirect)
    {
        if(dot(radiance,radiance)>0)
        {
            InterlockedAdd(g_HashGridCache_UpdateCellValueIndirectBuffer[4*cell],q.x);
            InterlockedAdd(g_HashGridCache_UpdateCellValueIndirectBuffer[4*cell+1],q.y);
            InterlockedAdd(g_HashGridCache_UpdateCellValueIndirectBuffer[4*cell+2],q.z);
        }
        InterlockedAdd(g_HashGridCache_UpdateCellValueIndirectBuffer[4*cell+3],q.w);
    }
    else
    {
        if(dot(radiance,radiance)>0)
        {
            InterlockedAdd(g_HashGridCache_UpdateCellValueBuffer[4*cell],q.x);
            InterlockedAdd(g_HashGridCache_UpdateCellValueBuffer[4*cell+1],q.y);
            InterlockedAdd(g_HashGridCache_UpdateCellValueBuffer[4*cell+2],q.z);
        }
        InterlockedAdd(g_HashGridCache_UpdateCellValueBuffer[4*cell+3],q.w);
    }
}
bool gi12TemporalFeedback(uint did,ShadingData sd)
{
    if(g_UseDirectLighting==0||g_UseTemporalFeedback!=1) return false;
    float4 h=mul(g_ViewProjection,float4(sd.posW,1));
    float3 clip=h.xyz/h.w;
    float2 uv=0.5f*float2(clip.x,-clip.y)+0.5f;
    if(any(uv<=0)||any(uv>=1)||clip.z<=0) return false;
    float2 previousUV=uv-g_VelocityBuffer.SampleLevel(g_NearestSampler,uv,0);
    if(any(previousUV<=0)||any(previousUV>=1)) return false;
    float4 previousClip=mul(g_Reprojection,float4(2*uv.x-1,1-2*uv.y,clip.z,1));
    float expectedZ=previousClip.z/previousClip.w;
    float actualZ=g_PreviousDepthBuffer.SampleLevel(g_NearestSampler,previousUV,0);
    // D3D positive-z linear depth (same native near/far contract).
    float expectedDepth=g_NearFar.x*g_NearFar.y/(g_NearFar.y-expectedZ*(g_NearFar.y-g_NearFar.x));
    float actualDepth=g_NearFar.x*g_NearFar.y/(g_NearFar.y-actualZ*(g_NearFar.y-g_NearFar.x));
    float3 previousNormal=normalize(2*g_PreviousNormalBuffer.SampleLevel(g_NearestSampler,previousUV,0).xyz-1);
    if(dot(previousNormal,sd.frame.N)<=0.5f||abs(actualDepth-expectedDepth)/expectedDepth>=0.05f) return false;
    float3 lighting=g_PrevCombinedIlluminationBuffer.SampleLevel(g_NearestSampler,previousUV,0).rgb;
    ScreenProbes_AccumulateRadiance(g_HashGridCache_VisibilityQueryBuffer[did],lighting);
    gi12AccumulateCell(g_HashGridCache_VisibilityCellBuffer[did],lighting,false);
    return true;
}
void gi12GenerateReservoir(uint did,bool multibounce)
{
    uint query=g_HashGridCache_VisibilityQueryBuffer[did];
    float3 origin;
    if(multibounce) origin=gi12LoadVisibility(query,float3(0,0,1)).posW;
    else origin=gi12ProbeOrigin(query);
    ShadingData sd=gi12LoadVisibility(did,float3(0,0,1));
    sd=gi12LoadVisibility(did,normalize(sd.posW-origin));
    SampleGenerator sg=SampleGenerator(uint2(did,0),g_FrameIndex);
    BSDFProperties props=amdGI12MaterialProperties(sd,sg);
    HashGridCache_Visibility visibility=HashGridCache_UnpackVisibility(g_HashGridCache_VisibilityBuffer[did]);
    if(!multibounce)
    {
        // Native first discovered emissive hit bypasses cache to avoid enlarged
        // emitter leaks; no emissive term is injected into a world cell.
        if(g_UseDirectLighting!=0 && visibility.is_front_face && dot(props.emission,props.emission)>0)
        {
            ScreenProbes_AccumulateRadiance(query,props.emission); return;
        }
        if(gi12TemporalFeedback(did,sd)) return;
    }
    Reservoir reservoir=sampleLightsListCone(sg,sd,props);
    bool bypass=distance(origin,sd.posW)<HashGridCache_GetCellSize(sd.posW);
    // Native UpdateMultibounceCells incorrectly indexes the compact shadow
    // queue by visibility ID. Keep an explicit visibility-indexed producer
    // contract, including secondary hits with an invalid NEE reservoir.
    g_AmdGI12VisibilityFlags[did]=bypass?1u:0u;
#ifdef USE_MULTI_BOUNCE
    if(!multibounce)
    {
        // Even an invalid NEE reservoir must resolve delayed indirect cache.
        uint resolve; InterlockedAdd(g_HashGridCache_ResolveCountBuffer[0],1,resolve);
        g_HashGridCache_ResolveBuffer[resolve]=did|(bypass?0x80000000u:0);
    }
#endif
    if(!reservoir.isValid())
    {
        // A failed NEE proposal is a zero observation, not an absent sample.
        // Emission/feedback exits above already handled their own contribution.
        gi12AccumulateCell(g_HashGridCache_VisibilityCellBuffer[did],float3(0),false);
        return;
    }
    uint ray; InterlockedAdd(g_HashGridCache_VisibilityRayCountBuffer[0],1,ray);
    g_HashGridCache_VisibilityRayBuffer[ray]=did|(bypass?0x80000000u:0);
    g_Reservoir_IndirectSampleBuffer[ray]=Reservoir_PackIndirectSample(origin,sd.posW);
    g_Reservoir_IndirectSampleMaterialBuffer[ray]=gi12PackAlbedo(props.diffuseReflectionAlbedo);
    g_Reservoir_IndirectSampleReservoirBuffer[ray]=packReservoir(reservoir);
}
[numthreads(64,1,1)]
void GenerateReservoirs(uint3 tid:SV_DispatchThreadID)
{
    uint did=tid.x+tid.y*4194240u;
    if(did>=g_HashGridCache_VisibilityCountBuffer0[0]) return;
    gi12GenerateReservoir(did,false);
}
#ifdef USE_MULTI_BOUNCE
[numthreads(64,1,1)]
void GenerateMultibounceReservoirs(uint3 tid:SV_DispatchThreadID)
{
    uint did=tid.x+tid.y*4194240u;
    if(did>=g_HashGridCache_VisibilityCountBuffer1[0]) return;
    gi12GenerateReservoir(did+g_HashGridCache_VisibilityCountBuffer0[0],true);
}
#endif
void PopulateCells(uint did)
{
    if(did>=g_HashGridCache_VisibilityRayCountBuffer[0]) return;
    uint packedIndex=g_HashGridCache_VisibilityRayBuffer[did];
    uint visibilityIndex=packedIndex&0x7fffffffu;
    float3 origin,world; Reservoir_UnpackIndirectSample(g_Reservoir_IndirectSampleBuffer[did],origin,world);
    ShadingData sd=gi12LoadVisibility(visibilityIndex,normalize(world-origin));
    Reservoir reservoir=unpackReservoir(g_Reservoir_IndirectSampleReservoirBuffer[did]);
    GI12LightSample light=gi12EvaluateLight(reservoir.lightSample.index,sd.posW,reservoir.lightSample.sampleParams);
    float3 lighting=0;
    if(gi12TraceShadow(sd,light.direction,light.distance))
    {
        SampleGenerator sg=SampleGenerator(uint2(visibilityIndex,0),g_FrameIndex);
        BSDFProperties properties=amdGI12MaterialProperties(sd,sg);
        float3 albedo=gi12UnpackAlbedo(g_Reservoir_IndirectSampleMaterialBuffer[did]);
        if(gi12ValidDiffuseReflection(sd,properties,light.direction))
            lighting=albedo*(saturate(dot(properties.guideNormal,light.direction))/3.14159265359f)*light.radiance*reservoir.W;
    }
    gi12AccumulateCell(g_HashGridCache_VisibilityCellBuffer[visibilityIndex],lighting,false);
    if((packedIndex>>31)!=0)
    {
        uint query=g_HashGridCache_VisibilityQueryBuffer[visibilityIndex];
        // Multibounce query indexes base visibility, never a screen probe query.
        // Resolve delayed multibounce through UpdateMultibounceCells, not here.
        if(visibilityIndex<g_HashGridCache_VisibilityCountBuffer0[0])
            ScreenProbes_AccumulateRadiance(query,all(isfinite(lighting))?lighting:float3(0));
    }
}
[numthreads(32,1,1)]
void PopulateCellsMain(uint3 did:SV_DispatchThreadID) { PopulateCells(did.x+did.y*2097120u); }
