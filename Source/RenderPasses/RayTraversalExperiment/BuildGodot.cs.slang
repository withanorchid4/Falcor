// Godot-compatible 4^3 RG32Uint block masks and 8^3 R8Uint region occupancy.
// Input is the experiment's existing conservative triangle-box occupancy.
cbuffer BuildGodotCB { uint3 gDims; uint gPattern; };
StructuredBuffer<uint> gOcc;
RWTexture3D<uint2> gGodotBlocks;
RWTexture3D<uint> gGodotRegions;
bool godotOccupied(uint3 p)
{
    if (any(p >= gDims)) return false;
    // Synthetic patterns used only by the source-semantics QA entrypoint.
    if (gPattern == 1u) return false;
    if (gPattern == 2u) return true;
    if (gPattern == 3u) return all(p == gDims / 2u);
    if (gPattern == 4u) return ((p.x * 17u + p.y * 13u + p.z * 7u) % 97u) == 0u;
    uint index = (p.z * gDims.y + p.y) * gDims.x + p.x;
    return ((gOcc[index / 32u] >> (index & 31u)) & 1u) != 0u;
}
[numthreads(4,4,4)]
void packGodotBlocks(uint3 id : SV_DispatchThreadID)
{
    uint3 shape = (gDims + 3u) / 4u;
    if (any(id >= shape)) return;
    uint2 bits = uint2(0);
    for (uint z = 0; z < 4u; ++z)
    for (uint y = 0; y < 4u; ++y)
    for (uint x = 0; x < 4u; ++x)
    {
        uint bit = z * 16u + y * 4u + x;
        bits[bit / 32u] |= uint(godotOccupied(id * 4u + uint3(x,y,z))) << (bit & 31u);
    }
    gGodotBlocks[id] = bits;
}
[numthreads(4,4,4)]
void reduceGodotRegions(uint3 id : SV_DispatchThreadID)
{
    uint3 regions = (gDims + 7u) / 8u;
    uint3 blocks = (gDims + 3u) / 4u;
    if (any(id >= regions)) return;
    uint value = 0u;
    for (uint z = 0; z < 2u; ++z)
    for (uint y = 0; y < 2u; ++y)
    for (uint x = 0; x < 2u; ++x)
    {
        uint3 p = id * 2u + uint3(x,y,z);
        if (all(p < blocks)) { uint2 bits = gGodotBlocks[p]; value |= bits.x | bits.y; }
    }
    gGodotRegions[id] = value != 0u ? 1u : 0u;
}
