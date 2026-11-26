import Scene.Camera.Camera;
import Scene.Camera.CameraData;
#define FFX_GPU 1
#define FFX_HLSL 1
#define FFX_WAVE 1
#define FFX_HLSL_SM 66
#define FFX_HALF 0
#define FFX_BRIXELIZER_TRAVERSAL_EPS (gSolveEpsilon / 8.0f)
cbuffer Params { uint2 gFrameDim; uint gStart; uint gEnd; float gSolveEpsilon; };
#include NATIVE_SDK_TRACE_HEADER
ConstantBuffer<FfxBrixelizerContextInfo> gContext;
cbuffer CameraCB { CameraData gCameraData; };
StructuredBuffer<uint> gTrees[24];
StructuredBuffer<uint> gMaps[24];
StructuredBuffer<uint> gBricks;
Texture3D<float> gAtlas;
SamplerState gSampler;
RWTexture2D<float4> gResult;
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
    FfxBrixelizerRayDesc d;
    d.start_cascade_id=gStart; d.end_cascade_id=gEnd;
    d.t_min=0; d.t_max=10000; d.origin=ray.origin; d.direction=ray.dir;
    FfxBrixelizerHitRaw hit;
    bool found=FfxBrixelizerTraverseRaw(d,hit);
    gResult[id.xy]=float4(found?hit.t:0,hit.iter_count,found?1:0,0);
}
