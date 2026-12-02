// AMD GI-1.2 Capsaicin v1.3 914b915 native discovery/population adaptation.
// MIT notice is reproduced in AmdGI12LightSampler.slang.
#ifndef AMD_GI12_TRACE_SLANG
#define AMD_GI12_TRACE_SLANG
// Slang imports do not export preprocessor macros to their importer.
#include "Scene/SceneDefines.slangh"
#include "AmdGI12LightSampler.slang"
#include "AmdGI12HashGrid.slang"
#include "AmdGI12ScreenProbes.slang"
import Scene.RaytracingInline;

ShadingData gi12LoadVisibility(uint index, float3 incidentDirection)
{
    HashGridCache_Visibility v=HashGridCache_UnpackVisibility(g_HashGridCache_VisibilityBuffer[index]);
    return amdGI12LoadSurface(v.instance_index,v.geometry_index,v.primitive_index,v.barycentrics,incidentDirection);
}
float3 gi12ProbeOrigin(uint query)
{
    uint probe=ScreenProbes_GetCellAndProbeIndex(query).y;
    uint2 seed=ScreenProbes_UnpackSeed(g_ScreenProbes_ProbeSpawnBuffer[probe]);
    return amdGI12ReconstructPosition((seed+0.5f)/g_BufferDimensions,g_DepthBuffer.Load(int3(seed,0)),g_ViewProjectionInverse);
}
// Triangle-only native visibility packing cannot represent procedural hits.
// The explicit build guard prevents silently treating unsupported geometry as sky.
#if SCENE_HAS_PROCEDURAL_GEOMETRY()
#error AMD GI12 native visibility adapter currently supports triangle meshes only.
#endif
bool gi12TraceClosest(float3 origin,float3 direction,float maxDistance,out HashGridCache_Visibility visibility,out float hitDistance)
{
    RayQuery<RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> q;
    RayDesc ray; ray.Origin=origin; ray.Direction=direction; ray.TMin=0; ray.TMax=maxDistance;
    q.TraceRayInline(gScene.rtAccel,RAY_FLAG_NONE,0xff,ray);
    while(q.Proceed())
    {
        if(q.CandidateType()==CANDIDATE_NON_OPAQUE_TRIANGLE)
        {
            TriangleHit h=getCandidateTriangleHit(q);
            VertexData v=gScene.getVertexData(h);
            if(!gScene.materials.alphaTest(v,gScene.getMaterialID(h.instanceID),0.f)) q.CommitNonOpaqueTriangleHit();
        }
    }
    visibility=(HashGridCache_Visibility)0;
    hitDistance=3.402823466e38f;
    if(q.CommittedStatus()==COMMITTED_NOTHING) return false;
    TriangleHit h=getCommittedTriangleHit(q);
    visibility.instance_index=h.instanceID.index; visibility.geometry_index=0;
    visibility.primitive_index=h.primitiveIndex; visibility.barycentrics=h.barycentrics;
    visibility.is_front_face=q.CommittedTriangleFrontFace(); hitDistance=q.CommittedRayT(); return true;
}
bool gi12TraceShadow(ShadingData sd,float3 direction,float maxDistance)
{
    float3 origin=amdGI12RayOrigin(sd,direction);
    // Keep the sampled finite-light endpoint fixed after normal offset.
    float3 segment=sd.posW+direction*maxDistance-origin;
    float distanceToLight=length(segment);
    if(maxDistance<1e20f && distanceToLight>0) direction=segment/distanceToLight;
    else distanceToLight=maxDistance;
    Ray ray=Ray(origin,direction,0.f,max(distanceToLight*(1.f-1e-5f),0.f));
    return traceSceneVisibilityRay<1>(ray,RAY_FLAG_NONE,0xff,false);
}
void gi12RegisterHit(uint query,HashGridCache_Visibility visibility,float3 origin,float3 direction,float hitDistance,bool multibounce,float3 brdf,float pdf)
{
    HashGridCache_Data data;
    data.eye_position=g_Eye; data.hit_position=origin+hitDistance*direction;
    data.direction=direction; data.hit_distance=hitDistance;
    uint tile; bool isNew; uint cell=HashGridCache_InsertCell(data,tile,isNew);
    if(cell==kGI1_InvalidId) return;
    uint previousDecay; InterlockedExchange(g_HashGridCache_DecayTileBuffer[tile],g_FrameIndex,previousDecay);
    uint index;
    if(multibounce)
    {
        InterlockedAdd(g_HashGridCache_VisibilityCountBuffer1[0],1,index);
        g_HashGridCache_MultibounceInfoBuffer[index]=HashGridCache_PackBRDF(brdf,pdf);
        index+=g_HashGridCache_VisibilityCountBuffer0[0];
    }
    else InterlockedAdd(g_HashGridCache_VisibilityCountBuffer0[0],1,index);
    g_HashGridCache_VisibilityBuffer[index]=HashGridCache_PackVisibility(visibility);
    g_HashGridCache_VisibilityCellBuffer[index]=cell;
    g_HashGridCache_VisibilityQueryBuffer[index]=query;
    requestLightSampleLocation(data.hit_position);
    if(isNew)
    {
        uint packed; InterlockedAdd(g_HashGridCache_PackedTileCountBuffer[0],1,packed);
        g_HashGridCache_PackedTileIndexBuffer[packed]=tile;
        for(uint i=0;i<g_HashGridCacheConstants.num_cells_per_tile_mip0;++i)
        {
            uint ci=HashGridCache_CellIndex(uint1(i),tile,0u);
            g_HashGridCache_ValueBuffer[ci]=uint2(0);
            for(uint c=0;c<4;++c) g_HashGridCache_UpdateCellValueBuffer[4*ci+c]=0;
#ifdef USE_MULTI_BOUNCE
            g_HashGridCache_ValueIndirectBuffer[ci]=uint2(0);
            // A purged/reused tile must not inherit delayed HT samples.
            for(uint c=0;c<4;++c) g_HashGridCache_UpdateCellValueIndirectBuffer[4*ci+c]=0;
#endif
        }
    }
    if(isNew||previousDecay!=g_FrameIndex)
    {
        uint update; InterlockedAdd(g_HashGridCache_UpdateTileCountBuffer[0],1,update);
        g_HashGridCache_UpdateTileBuffer[update]=tile;
    }
#ifdef DEBUG_HASH_CELLS
    if(isNew)
    {
        for(uint offset=0;offset<g_HashGridCacheConstants.num_cells_per_tile;++offset)
            g_HashGridCache_DebugCellBuffer[HashGridCache_CellIndex(uint1(offset),tile)]=HashGridCache_ClearDebugCell();
    }
    float4 packedDebug;
    uint debugCell=HashGridCache_PackDebugCell(data,tile,packedDebug);
    uint previousDebug;
    InterlockedExchange(g_HashGridCache_DebugDecayCellBuffer[debugCell],g_FrameIndex,previousDebug);
    if(previousDebug!=g_FrameIndex) g_HashGridCache_DebugCellBuffer[debugCell]=packedDebug;
#endif
}
void PopulateScreenProbes(uint did)
{
    uint tiles=((g_BufferDimensions.x+g_ScreenProbesConstants.probe_spawn_tile_size-1)/g_ScreenProbesConstants.probe_spawn_tile_size)*((g_BufferDimensions.y+g_ScreenProbesConstants.probe_spawn_tile_size-1)/g_ScreenProbesConstants.probe_spawn_tile_size);
    uint count=g_ScreenProbes_ProbeSpawnScanBuffer[tiles-1]+g_ScreenProbes_ProbeSpawnIndexBuffer[tiles-1];
    uint probe=ScreenProbes_GetCellAndProbeIndex(did).y;
    if(probe>=count) return;
    uint2 seed=ScreenProbes_UnpackSeed(g_ScreenProbes_ProbeSpawnBuffer[probe]);
    if(dot(g_GeometryNormalBuffer.Load(int3(seed,0)).xyz,g_GeometryNormalBuffer.Load(int3(seed,0)).xyz)==0) return;
    float3 direction=ScreenProbes_UnpackSample(g_ScreenProbes_ProbeSpawnSampleBuffer[did]);
    ShadingData sd=amdGI12LoadSurface(gVBuffer.Load(int3(seed,0)),amdGI12PrimaryDirection(seed));
    float3 origin=amdGI12RayOrigin(sd,direction);
    HashGridCache_Visibility visibility; float hitDistance;
    float3 sky=0;
    if(gi12TraceClosest(origin,direction,1e30f,visibility,hitDistance))
        gi12RegisterHit(did,visibility,origin,direction,hitDistance,false,float3(0),0);
    else if(g_UseDirectLighting!=0) sky=gi12Environment(direction);
    g_ScreenProbes_ProbeSpawnRadianceBuffer[did]=ScreenProbes_PackRadiance(float4(sky,hitDistance));
}
[numthreads(32,1,1)]
void PopulateScreenProbesMain(uint did:SV_DispatchThreadID) { PopulateScreenProbes(did); }
#ifdef USE_MULTI_BOUNCE
void PopulateMultibounceCells(uint did)
{
    if(did>=g_HashGridCache_VisibilityCountBuffer0[0]) return;
    SampleGenerator sg=SampleGenerator(uint2(did,0),g_FrameIndex);
    if(sampleNext1D(sg)<=g_HashGridCacheConstants.discard_multibounce_ray_probability) return;
    float3 origin0=gi12ProbeOrigin(g_HashGridCache_VisibilityQueryBuffer[did]);
    ShadingData sd=gi12LoadVisibility(did,float3(0,0,1));
    sd=gi12LoadVisibility(did,normalize(sd.posW-origin0));
    BSDFProperties props=amdGI12MaterialProperties(sd,sg);
    float2 u=sampleNext2D(sg); float phi=6.28318530718f*u.y;
    float3 n=props.guideNormal; float3 tangent=normalize(cross(abs(n.z)<0.999f?float3(0,0,1):float3(0,1,0),n));
    float3 direction=normalize(tangent*(sqrt(u.x)*cos(phi))+cross(n,tangent)*(sqrt(u.x)*sin(phi))+n*sqrt(1-u.x));
    float pdf=saturate(dot(n,direction))/3.14159265359f;
    float3 brdf=props.diffuseReflectionAlbedo*pdf;
    // Reject once without retry: this preserves the original proposal PDF and
    // leaves BRDF/PDF and Russian-roulette discard correction consistent.
    if(pdf<=0 || !gi12ValidDiffuseReflection(sd,props,direction)) return;
    float3 origin=amdGI12RayOrigin(sd,direction);
    HashGridCache_Visibility visibility; float hitDistance;
    if(gi12TraceClosest(origin,direction,1e30f,visibility,hitDistance))
        gi12RegisterHit(did,visibility,origin,direction,hitDistance,true,brdf,pdf);
    // Native delayed estimator intentionally does not add sky/emission on miss.
}
[numthreads(32,1,1)]
void PopulateMultibounceCellsMain(uint did:SV_DispatchThreadID) { PopulateMultibounceCells(did); }
#endif
#endif
