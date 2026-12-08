// Independent single-volume 4^3 masks, not VVGI's unavailable clipmap allocator.
cbuffer VVGIBuildCB
{
    uint3 gDims; uint gBuildLevel;
    uint3 gGroupShape; uint gDestinationOffset;
    uint3 gSourceShape; uint gSourceOffset;
};
StructuredBuffer<uint> gOcc;
RWStructuredBuffer<uint> gMasks;
[numthreads(256,1,1)]
void buildVVGIMasks(uint3 id : SV_DispatchThreadID)
{
    uint i = id.x + id.y * 65535u * 256u;
    if (i >= gGroupShape.x * gGroupShape.y * gGroupShape.z) return;
    uint3 base = uint3(i % gGroupShape.x, (i / gGroupShape.x) % gGroupShape.y,
        i / (gGroupShape.x * gGroupShape.y)) * 4u;
    uint2 mask = uint2(0);
    for (uint z = 0; z < 4; z++) for (uint y = 0; y < 4; y++) for (uint x = 0; x < 4; x++)
    {
        uint3 p = base + uint3(x,y,z);
        bool active = false;
        if (gBuildLevel == 0u)
        {
            if (all(p < gDims))
            {
                uint index = (p.z * gDims.y + p.y) * gDims.x + p.x;
                active = ((gOcc[index / 32u] >> (index & 31u)) & 1u) != 0u;
            }
        }
        else if (all(p < gSourceShape))
        {
            uint address = gSourceOffset + 2u * ((p.z * gSourceShape.y + p.y) * gSourceShape.x + p.x);
            active = (gMasks[address] | gMasks[address + 1u]) != 0u;
        }
        uint bit = x + 4u*y + 16u*z;
        mask[bit / 32u] |= uint(active) << (bit & 31u);
    }
    gMasks[gDestinationOffset + 2u*i] = mask.x;
    gMasks[gDestinationOffset + 2u*i + 1u] = mask.y;
}
