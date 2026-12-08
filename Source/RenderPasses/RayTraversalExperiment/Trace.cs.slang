import Scene.Camera.Camera;
import Scene.Camera.CameraData;
#if ALGORITHM == 8
import Scene.Scene;
#endif
#include "Common.slang"
#include "Workload.slang"
#include "ResultStatus.slang"
cbuffer CameraCB {CameraData gCameraData;};
RWTexture2D<float4> gResult;
cbuffer WorkloadRayCB { uint gWorkloadDiffuse; uint gExternalSecondary; };
static float secondaryTMin=0,secondaryTMax=1e30;
StructuredBuffer<float4> gWorkloadRays;
#if ALGORITHM <= 1
#include "SDF.slang"
#elif ALGORITHM == 2 || ALGORITHM == 9
#include "DDA.slang"
#elif ALGORITHM == 3
#include "HDDA.slang"
#elif ALGORITHM == 4 && !PACKED_FULL_LEVELS
#include "PackedHDDA.slang"
#elif ALGORITHM == 4 || ALGORITHM == 18
#include "PackedHDDA_Legacy.slang"
#elif ALGORITHM == 5
#include "FastHDDA.slang"
#elif ALGORITHM == 6 || ALGORITHM == 7
#include "ROMA.slang"
#elif ALGORITHM == 17
#include "FastHDDA_VVGI.slang"
#elif ALGORITHM == 16
#include "BrickRoma.slang"
#elif ALGORITHM == 19
#include "GVDBSource.slang"
#elif ALGORITHM == 20 || ALGORITHM == 21
#include "GlobalBDF.slang"
#elif ALGORITHM != 8
#error Unsupported or retired traversal algorithm ID
#endif
[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID)
{
    if(any(id.xy>=gFrameDim))return;
    // Read camera parameters only; never change scene jitter, aspect or lens.
    Camera camera;camera.data=gCameraData;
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
        if(gExternalSecondary!=0){secondaryTMin=gWorkloadRays[i+1].w;secondaryTMax=gWorkloadRays[i+2].x;}
    }
#if ALGORITHM == 8
    ray.tMin=0;ray.tMax=1e30;
    RayQuery<RAY_FLAG_FORCE_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
    query.TraceRayInline(gScene.rtAccel,RAY_FLAG_NONE,0xff,ray.toRayDesc());
    while(query.Proceed()){}
    bool hit=query.CommittedStatus()==COMMITTED_TRIANGLE_HIT;
    gResult[id.xy]=float4(hit?query.CommittedRayT():0,0,hit?1:0,0);
#elif ALGORITHM == 19
    gResult[id.xy]=gvdbSourceTraverse(ray.origin,ray.dir);
#else
    gResult[id.xy]=traverse(ray.origin,ray.dir);
#ifdef WORKLOAD_DIAGNOSTIC
    // Keep the 24-word ABI: ID17 unresolved/invalid/budget are not hit/miss.
    // ID17 is not currently enabled by the host workload diagnostic gate.
    if(ALGORITHM != 17 || resultStatus(ALGORITHM,gResult[id.xy]) == 0u) {
        if(gResult[id.xy].z>0) WC(20); else WC(21);
    }
    // WC22 remains the raw budget bit, never an unresolved/invalid counter.
    if((uint(gResult[id.xy].w)&2u)!=0) WC(22);
    storeWorkload(id.xy,gFrameDim);
#endif
#endif
}
