// Adaptation of user-supplied VVGITrace.fxh::VVGI_TraceHDDANewMethod.
// Preserve old FastHDDA separately. Adopt 1/4/16/64 levels, occupancy caching,
// and shared boundary computation. Reuse our packed layout (NOT VVGI's
// 4^3 masks at every level). No CELL/8 position bias or epsilon ray skipping.
// IMPORTANT deviation: exact integer parent exits replace VVGI's float tMax
// stack; float exits can disagree with cell membership at rounded boundaries.
float4 traverse(float3 origin, float3 dir)
{
    float t = 0.0, end = 1e30;
    for (uint a = 0; a < 3; a++)
    {
        if (dir[a] == 0.0)
        {
            if (origin[a] < BOX_MIN[a] || origin[a] >= BOX_MAX[a]) return float4(0);
        }
        else
        {
            float aa = (BOX_MIN[a] - origin[a]) / dir[a];
            float bb = (BOX_MAX[a] - origin[a]) / dir[a];
            t = max(t, min(aa, bb)); end = min(end, max(aa, bb));
        }
    }
    if (t >= end) return float4(0);
    float3 gridOrigin = (origin - LO) / CELL + 0.5;
    float3 gridDir = dir / CELL;
    float3 q = gridOrigin + gridDir * t;
    int3 voxel = int3(floor(q));
    int3 signs = int3(0);
    float3 inverse = float3(0);
    for (uint a = 0; a < 3; a++)
    {
        if (dir[a] < 0.0 && q[a] == floor(q[a])) voxel[a]--;
        voxel[a] = clamp(voxel[a], 0, int3(gDims)[a] - 1);
        if (dir[a] != 0.0)
        {
            signs[a] = dir[a] > 0.0 ? 1 : -1;
            inverse[a] = CELL / dir[a];
        }
    }
    uint level = 3;
    uint cachedAddress = 0xffffffffu;
    uint2 mask = uint2(0);
    uint visits = 0;
    bool hit = false;
    while (all(voxel >= int3(0)) && all(voxel < int3(gDims)) && t < end && visits < MAX_VISITS * 8u)
    {
        visits++;
        uint shift = 2u * level;
        int size = 1 << shift;
        int3 block = (voxel >> uint3(shift)) << uint3(shift);
        uint3 v = uint3(voxel) >> uint3(shift);
        uint address, bit;
        if (level <= 1u)
        {
            uint3 leaf = uint3(voxel) >> uint3(2u);
            address = ((leaf.z * B4Y + leaf.y) * B4X + leaf.x) * 2u;
            uint3 local = uint3(voxel) & uint3(3u);
            bit = local.z * 16u + local.y * 4u + local.x;
            if (address != cachedAddress)
            {
                mask = uint2(packed[address], packed[address + 1u]);
                cachedAddress = address;
            }
        }
        else
        {
            uint index = level == 2u ? (v.z * B16Y + v.y) * B16X + v.x : (v.z * B64Y + v.y) * B64X + v.x;
            address = (level == 2u ? R16_OFFSET : R64_OFFSET) + index / 32u;
            bit = index & 31u;
            if (address != cachedAddress)
            {
                mask = uint2(packed[address], 0u);
                cachedAddress = address;
            }
        }
        bool occupiedNode = level == 1u ? ((mask.x | mask.y) != 0u) :
            (((select(mask.x, mask.y, bit >= 32u) >> (bit & 31u)) & 1u) != 0u);
        if (occupiedNode && level == 0u) { hit = true; break; }

        // Unlike the old unified implementation, do not reconstruct a position
        // on a descent that does not move. The compiler may sink these shared
        // boundary expressions into the advancing path.
        int3 boundary = block + select(int3(0), int3(size), dir > float3(0));
        float3 crossing = select((float3(boundary) - gridOrigin) * inverse, float3(1e30), dir == float3(0));
        float closest = min(crossing.x, min(crossing.y, crossing.z));
        if (occupiedNode)
        {
            level--;
            continue;
        }
        int3 oldVoxel = voxel;
        float3 position = gridOrigin + gridDir * closest;
        voxel = clamp(int3(floor(position)), block, block + size - 1);
        bool3 crossed = crossing <= float3(closest);
        voxel = select(voxel, block + select(int3(-1), int3(size), dir > float3(0)), crossed);
        // Preserve the baseline's exact-boundary correction, not VVGI's
        // baseVoxelSize/8 sampling bias (which its source warns may skip cells).
        float3 lower = (float3(voxel) - gridOrigin) * inverse;
        float3 upper = (float3(voxel + 1) - gridOrigin) * inverse;
        bool3 positive = dir > float3(0);
        bool3 decrease = select(lower <= float3(closest), lower > float3(closest), positive);
        bool3 increase = select(upper > float3(closest), upper <= float3(closest), positive);
        bool3 correct = (!crossed) & (dir != float3(0));
        voxel += select(int3(0), int3(1), correct & increase) - select(int3(0), int3(1), correct & decrease);
        voxel = select(clamp(voxel, block, block + size - 1), voxel, crossed);
        t = max(t, closest);
        // Exact-boundary adaptation: ascend iff an integer parent was left.
        // VVGI's epsilon-biased float exit-time stack is not used here.
        while (level < 3u)
        {
            uint parentShift = 2u * (level + 1u);
            bool leftParent = any((oldVoxel >> uint3(parentShift)) != (voxel >> uint3(parentShift)));
            if (!leftParent) break;
            level++;
        }
    }
    bool exhausted = visits >= MAX_VISITS * 8u && !hit && t < end;
    return float4(t, float(visits), hit ? 1.0 : 0.0, exhausted ? 2.0 : 0.0);
}
