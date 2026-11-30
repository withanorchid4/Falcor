// Godot HDDAGI debug trace, fixed commit da1410fa3516d08cc31b6e86bd6673b9ce776316.
// Single-volume adaptation of hddagi_debug.glsl:73-234 (MIT; see LICENSE-GODOT.txt).
// Default debug precision: 10 fractional bits; region/block/voxel = 8/4/1.
// No float position reconstruction or extra 64-cell occupancy level.
Texture3D<uint2> godotBlocks;
Texture3D<uint> godotRegions;
static const int GODOT_FP_BITS = 10;
static const int GODOT_FP_SCALE = 1024;

// Preserve the source's low-32-bit integer multiplication explicitly. Masked
// zero axes never divide by zero or convert infinity to integer in this port.
int3 godotMulShift(int3 a, int3 b)
{
    return int3(uint3(a) * uint3(b)) >> GODOT_FP_BITS;
}

// Input uses integer voxel boundaries (not centers). start must be inside the
// volume. Output hitCell is the actual quantized-ray voxel, not an exact-ray hit.
bool godotTraceGrid(float3 start, float3 dir, out int3 hitCell, out uint visits, out bool exhausted)
{
    const int REGION = 0, BLOCK = 1, VOXEL = 2;
    int3 masks[3] = {int3(8191), int3(4095), int3(1023)};
    bool3 limitDir = dir > float3(0);
    int3 step = select(int3(0), int3(1), limitDir);
    int3 raySign = int3(sign(dir));
    int3 dirFP = int3(dir * float(GODOT_FP_SCALE));
    bool3 zero = abs(dir) < float3(1.0 / 127.0);
    int3 inverse = int3(0);
    for (uint a = 0; a < 3; ++a)
        if (!zero[a]) inverse[a] = int(float(GODOT_FP_SCALE) / dir[a]);
    int3 limits[3];
    limits[REGION] = ((int3(gDims) << GODOT_FP_BITS) - int3(1)) * step;
    int3 pos = int3(start * float(GODOT_FP_SCALE));
    int level = REGION;
    int3 regionBase = int3(0);
    uint2 block = uint2(0);
    visits = 0;
    hitCell = int3(-1);
    exhausted = false;
    if (any(pos < int3(0)) || any(pos >= (int3(gDims) << GODOT_FP_BITS))) return false;
    while (visits < MAX_VISITS * 8u)
    {
        visits++;
        // Same hot-to-cold ordering and per-ray current-block cache as Godot.
        if (level == VOXEL)
        {
            int3 local = (pos & masks[BLOCK]) >> GODOT_FP_BITS;
            uint index = uint(local.z * 16 + local.y * 4 + local.x);
            if (index < 32u)
            {
                if ((block.x & (1u << index)) != 0u) { hitCell = pos >> GODOT_FP_BITS; return true; }
            }
            else if ((block.y & (1u << (index - 32u))) != 0u) { hitCell = pos >> GODOT_FP_BITS; return true; }
        }
        else if (level == BLOCK)
        {
            int3 local = (pos & masks[REGION]) >> (GODOT_FP_BITS + 2);
            block = godotBlocks.Load(int4(regionBase + local, 0));
            if (any(block != uint2(0)))
            {
                level = VOXEL;
                limits[VOXEL] = pos - (pos & masks[BLOCK]) + step * (masks[BLOCK] + int3(1));
                continue;
            }
        }
        else
        {
            int3 region = pos >> (GODOT_FP_BITS + 3);
            if (godotRegions.Load(int4(region, 0)) != 0u)
            {
                regionBase = region << 1;
                level = BLOCK;
                limits[BLOCK] = pos - (pos & masks[REGION]) + step * (masks[REGION] + int3(1));
                continue;
            }
        }
        int3 mask = masks[level];
        int3 diff = mask * step - (pos & mask);
        int3 tv = select(godotMulShift(diff, inverse), int3(0x7fffffff), zero);
        int t = min(tv.x, min(tv.y, tv.z));
        int3 advanceBox = diff + raySign;
        int3 advanceT = godotMulShift(dirFP, int3(t));
        pos += select(advanceT, advanceBox, tv == int3(t));
        while (true)
        {
            if (all((pos < limits[level]) == limitDir)) break;
            level--;
            if (level < REGION) return false;
        }
    }
    exhausted = true;
    return false;
}

float4 traverse(float3 origin, float3 dir)
{
    // Required camera-ray adapter: Godot assumes the start lies in a cascade;
    // our single scene volume also accepts exterior camera origins.
    float entry = 0.0, exit = 1e30;
    for (uint a = 0; a < 3; ++a)
    {
        if (dir[a] == 0.0)
        {
            if (origin[a] < BOX_MIN[a] || origin[a] >= BOX_MAX[a]) return float4(0);
        }
        else
        {
            float aa = (BOX_MIN[a] - origin[a]) / dir[a];
            float bb = (BOX_MAX[a] - origin[a]) / dir[a];
            entry = max(entry, min(aa, bb)); exit = min(exit, max(aa, bb));
        }
    }
    if (entry >= exit) return float4(0);
    float3 gridOrigin = (origin - LO) / CELL + 0.5;
    float3 start = gridOrigin + (dir / CELL) * entry;
    // Only external entry is clamped to the interior representable fixed-point
    // range. Internal boundary starts retain Godot's truncation/first-cell rule.
    if (entry > 0.0 || any(start < float3(0)) || any(start >= float3(gDims)))
        start = clamp(start, float3(0), float3(gDims) - 1.0 / float(GODOT_FP_SCALE));
    int3 cell; uint visits; bool exhausted;
    bool hit = godotTraceGrid(start, dir, cell, visits, exhausted);
    // Godot returns cell/side, not exact original-ray depth. Report distance to
    // selected cell's near face for visualization; this does NOT drive stepping.
    float depth = entry;
    if (hit)
    {
        float nearT = -1e30;
        for (uint a = 0; a < 3; ++a)
            if (dir[a] != 0.0)
            {
                float face = float(cell[a] + (dir[a] < 0.0 ? 1 : 0));
                nearT = max(nearT, (face - gridOrigin[a]) * CELL / dir[a]);
            }
        depth = max(entry, nearT);
    }
    return float4(depth, float(visits), hit ? 1.0 : 0.0, exhausted ? 2.0 : 0.0);
}
