#define ALGORITHM 3
#define PACKED_FULL_LEVELS false
#include "Common.slang"
#include "HDDA.slang"
struct QARay { float4 origin; float4 direction; };
StructuredBuffer<QARay> qaRays;
RWTexture2D<float4> qaResult;
cbuffer QACB { uint count; };
[numthreads(64,1,1)]
void main(uint3 id:SV_DispatchThreadID) {
    if(id.x<count) qaResult[uint2(id.x,0)]=traverse(qaRays[id.x].origin.xyz,qaRays[id.x].direction.xyz);
}
