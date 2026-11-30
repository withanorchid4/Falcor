import Scene.Camera.Camera;
import Scene.Camera.CameraData;
#if ALGORITHM == 8
import Scene.Scene;
#endif
#include "Common.slang"
cbuffer CameraCB {CameraData gCameraData;};
RWTexture2D<float4> gResult;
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
#elif ALGORITHM <= 7
#include "ROMA.slang"
#elif ALGORITHM == 17
#include "FastHDDA_VVGI.slang"
#elif ALGORITHM == 16
#include "BrickRoma.slang"
#elif ALGORITHM == 19
#include "GVDBSource.slang"
#elif ALGORITHM >= 10
#include "Brixelizer.slang"
#endif
[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID)
{
    if(any(id.xy>=gFrameDim))return;
    // Read camera parameters only; never change scene jitter, aspect or lens.
    Camera camera;camera.data=gCameraData;
    Ray ray=camera.computeRayPinhole(id.xy,gFrameDim,false);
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
#endif
}
