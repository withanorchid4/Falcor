#include "Common.slang"
#include "PackedHDDA.slang"
struct TestRay { float4 start; float4 direction; };
StructuredBuffer<TestRay> testRays;
RWTexture2D<float4> qaResult;
cbuffer QACB { uint count; };
[numthreads(64,1,1)]
void main(uint3 id : SV_DispatchThreadID)
{
    if (id.x >= count) return;
    TestRay ray = testRays[id.x];
    int3 cell; uint visits; bool exhausted;
    if (ray.start.w != 0.0)
    {
        // Camera wrapper test: world origin, unit cell and LO=0 in the harness.
        qaResult[uint2(id.x,0)] = traverse(ray.start.xyz, ray.direction.xyz);
        return;
    }
    bool hit = godotTraceGrid(ray.start.xyz, ray.direction.xyz, cell, visits, exhausted);
    // Misses retain their actual query count. Hit status is encoded by cell;
    // exhaustion has a negative -(visits+1) code, distinct from ordinary miss.
    qaResult[uint2(id.x,0)] = float4(float3(cell), exhausted ? -float(visits + 1u) : float(visits));
}
