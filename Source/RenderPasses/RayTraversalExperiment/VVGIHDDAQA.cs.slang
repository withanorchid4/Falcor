#define ALGORITHM 17
#define PACKED_FULL_LEVELS 0
#define ROMA_ANY_HIT 0
#include "Common.slang"
static float secondaryTMin = 0, secondaryTMax = 1e30;
#include "FastHDDA_VVGI.slang"
struct QARay { float4 origin; float4 direction; }; // origin.w=tmin, direction.w=tmax
StructuredBuffer<QARay> qaRays;
RWTexture2D<float4> qaResult;
cbuffer QACB { uint count; };
[numthreads(64,1,1)]
void main(uint3 id : SV_DispatchThreadID)
{
    if(id.x >= count) return;
    QARay r = qaRays[id.x];
    secondaryTMin = r.origin.w; secondaryTMax = r.direction.w;
    qaResult[uint2(id.x,0)] = traverse(r.origin.xyz,r.direction.xyz);
}
