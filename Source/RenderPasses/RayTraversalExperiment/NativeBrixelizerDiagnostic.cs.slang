import Scene.Camera.Camera;
import Scene.Camera.CameraData;
#define FFX_GPU 1
#define FFX_HLSL 1
#define FFX_WAVE 1
#define FFX_HLSL_SM 66
#define FFX_HALF 0
#define FFX_BRIXELIZER_TRAVERSAL_EPS (gSolveEpsilon / 8.0f)
cbuffer Params { uint2 gFrameDim; uint gStart; uint gEnd; float gSolveEpsilon; float gDuplicateOffset; uint gWorkloadDiffuse; uint gExternalSecondary; };
StructuredBuffer<float4> gWorkloadRays;
static uint gDuplicateWitness = 0;
RWTexture2D<uint> gWitness;
static uint gTerminalCascade = 0xffffffff;
static uint gOracleCascade, gOracleBrick;
static float gOracleT;
static bool gOracleHit;
#include "Workload.slang"
#include "NativeBrixelizerDiagnosticTrace.h"
ConstantBuffer<FfxBrixelizerContextInfo> gContext;
cbuffer CameraCB { CameraData gCameraData; };
StructuredBuffer<uint> gTrees[24];
StructuredBuffer<uint> gMaps[24];
StructuredBuffer<uint> gBricks;
Texture3D<float> gAtlas;
SamplerState gSampler;
RWTexture2D<float4> gResult;
RWTexture2D<uint4> gOracle;
FfxFloat32x3 LoadCascadeAABBTreesFloat3(FfxUInt32 c, FfxUInt32 i) { return asfloat(uint3(gTrees[c][i],gTrees[c][i+1],gTrees[c][i+2])); }
FfxUInt32 LoadCascadeAABBTreesUInt(FfxUInt32 c,FfxUInt32 i) { return gTrees[c][i]; }
FfxUInt32 LoadBricksAABB(FfxUInt32 i) { return gBricks[i]; }
FfxBrixelizerCascadeInfo GetCascadeInfo(FfxUInt32 c) { return gContext.cascades[c]; }
FfxFloat32 SampleSDFAtlas(FfxFloat32x3 p) { return gAtlas.SampleLevel(gSampler,p,0); }
FfxUInt32 LoadCascadeBrickMapArrayUniform(FfxUInt32 c,FfxUInt32 i) { return gMaps[c][i]; }
[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID)
{
    if(any(id.xy>=gFrameDim)) return;
    Camera camera; camera.data=gCameraData;
    Ray ray=camera.computeRayPinhole(id.xy,gFrameDim,false);
    if(gWorkloadDiffuse!=0) {
        uint i=(id.y*gFrameDim.x+id.x)*(gExternalSecondary!=0?3u:2u);float4 o=gWorkloadRays[i];
        if(o.w==0) { gResult[id.xy]=float4(0);
#ifdef WORKLOAD_DIAGNOSTIC
            WC(23);storeWorkload(id.xy,gFrameDim);
#endif
            return;
        }
        ray.origin=o.xyz;ray.dir=gWorkloadRays[i+1].xyz;
    }
#if ABLATION_VARIANT == 4
    gResult[id.xy]=float4(ray.origin.x+ray.dir.x,0,0,0);
#else
#if ABLATION_VARIANT == 1
    uint4 oracle=gOracle[id.xy];
    gOracleCascade=oracle.x; gOracleBrick=oracle.y; gOracleT=asfloat(oracle.z); gOracleHit=oracle.w!=0;
#endif
    FfxBrixelizerRayDesc d;
    d.start_cascade_id=gStart; d.end_cascade_id=gEnd;
    d.t_min=0; d.t_max=10000; d.origin=ray.origin; d.direction=ray.dir;
    if(gExternalSecondary!=0 && gWorkloadDiffuse!=0) {uint i=(id.y*gFrameDim.x+id.x)*3;d.t_min=gWorkloadRays[i+1].w;d.t_max=gWorkloadRays[i+2].x;}
    FfxBrixelizerHitRaw hit;
    bool found=FfxBrixelizerTraverseRaw(d,hit);
#if ABLATION_RECORD
    gOracle[id.xy]=uint4(gTerminalCascade,found?hit.brick_id:0xffffffff,asuint(found?hit.t:0),found?1:0);
#endif
    gResult[id.xy]=float4(found?hit.t:0,hit.iter_count,found?1:0,0);
#ifdef WORKLOAD_DIAGNOSTIC
    if(found) WC(20); else WC(21);
    storeWorkload(id.xy,gFrameDim);
#endif
#if ABLATION_VARIANT == 3
    gWitness[id.xy]=gDuplicateWitness;
#endif
#if ABLATION_VARIANT == 1
    // w exposes termination identity; y deliberately retains hierarchy-only iterations.
    gResult[id.xy].w=(found==gOracleHit && (!found || gTerminalCascade==gOracleCascade && hit.brick_id==gOracleBrick))?0:1;
#endif
#endif
}
