// Single-volume adaptation of VVGITrace.fxh::VVGI_TraceHDDANewMethod + TraceLayer.
// Source SHA256: a893e4182631c88c3ff470b3d04c4189fb7a304fe269f2b12bda9e64d217b115
// See README: physical clipmap helper and per-layer distance budgets are NOT available.
cbuffer VVGICB { uint4 gVVGILevelInfo[4]; }; // mask-group shape, word offset
StructuredBuffer<uint> vvgiMasks;
// Only for interval repair: intersect the ACTUAL occupied leaf, not its h/8 sample.
// origin is tmin-shifted and BOX_MIN-local; dir already has TraceLayer's adjustment.
float4 vvgiFiniteLeaf(float3 origin, float3 dir, int3 node, float span, float offset, uint visits)
{
    float3 a = (float3(node) * CELL - origin) / dir;
    float3 b = ((float3(node) + 1.0) * CELL - origin) / dir;
    if (!all(isfinite(a)) || !all(isfinite(b))) return float4(0, float(visits), 0, 4);
    float entry = max(0.0, max(min(a.x, b.x), max(min(a.y, b.y), min(a.z, b.z))));
    float exit = min(span, min(max(a.x, b.x), min(max(a.y, b.y), max(a.z, b.z))));
    if (entry <= exit) return float4(min(secondaryTMax, max(offset, offset + entry)), float(visits), 1, 0);
    // The biased leaf need not intersect this segment. Clamping would fabricate a hit.
    return float4(0, float(visits), 0, 16);
}

// Constant-cost short/empty-loop repair. Failure to confirm is UNRESOLVED, not miss:
// a boundary-adjacent leaf or another cell in the segment may still be occupied.
float4 vvgiShortSegment(float3 origin, float3 dir, float span, float offset)
{
    float3 p = floor(origin / CELL);
    if (!all(isfinite(p)) || any(abs(p) >= float3(2147483520.0))) return float4(0, 0, 0, 4);
    int3 node = int3(p);
    uint4 info = gVVGILevelInfo[0];
    uint3 group = uint3(max(node, int3(0))) / 4u;
    if (all(node >= int3(0)) && all(group < info.xyz))
    {
        uint address = info.w + 2u * ((group.z * info.y + group.y) * info.x + group.x);
        uint bit = (uint(node.x) & 3u) + 4u * (uint(node.y) & 3u) + 16u * (uint(node.z) & 3u);
        uint word = vvgiMasks[address + (bit >> 5u)];
        if (((word >> (bit & 31u)) & 1u) != 0u)
            return vvgiFiniteLeaf(origin, dir, node, span, offset, 1u);
    }
    return float4(0, 1, 0, 16);
}

float4 traverse(float3 origin, float3 dir)
{
    if (!all(isfinite(origin)) || !all(isfinite(dir)) || !isfinite(secondaryTMin) ||
        !isfinite(secondaryTMax) || secondaryTMin < 0.0 || secondaryTMax < secondaryTMin)
        return float4(0, 0, 0, 4);
    // TraceLayer clamps zero to NEGATIVE epsilon and does not renormalize.
    dir = select(float3(-1), float3(1), dir > float3(0)) * max(abs(dir), float3(1e-5));
    float offset = secondaryTMin;
    origin += dir * offset;
    if (!all(isfinite(origin))) return float4(0, 0, 0, 4);
    float span = secondaryTMax - offset;
    if (span <= 2e-5) return vvgiShortSegment(origin - BOX_MIN, dir, span, offset);
    // Repository voxel centers are LO; the full clipmap origin is BOX_MIN.
    // Reference safety border is h/2 inside the full volume, not padded masks.
    float3 boxMin = BOX_MIN + CELL * 0.5;
    float3 boxMax = BOX_MAX - CELL * 0.5;
    float3 aa = (boxMin - origin) / dir, bb = (boxMax - origin) / dir;
    if (!all(isfinite(aa)) || !all(isfinite(bb))) return float4(0, 0, 0, 4);
    float start = max(0.0, max(min(aa.x, bb.x), max(min(aa.y, bb.y), min(aa.z, bb.z))));
    float end = min(max(aa.x, bb.x), min(max(aa.y, bb.y), max(aa.z, bb.z)));
    if (end < start || end < 0.0)
    {
        // A finite segment may lie entirely in the reference safety-border exclusion.
        if (secondaryTMax < 1e29) return vvgiShortSegment(origin - BOX_MIN, dir, span, offset);
        return float4(0);
    }
    start += 1e-5;
    end = min(end - 1e-5, span);
    if (start >= end && secondaryTMax < 1e29)
        return vvgiShortSegment(origin - BOX_MIN, dir, span, offset);
    // Unknown VVGIHDDAMaxIter[layer]*h distance cap deliberately not invented.
    const uint maxIter = 1024u;
    float tMax[4] = {0, 0, 0, 0};
    uint lev = 3u;
    tMax[lev] = (1.0 - 1e-5) * end;
    float3 rayStart = origin - BOX_MIN;
    float3 inverse = 1.0 / dir;
    float3 floorOffset = select(float3(1), float3(0), dir < float3(0));
    float curTime = start;
    float3 curRayPos = rayStart + dir * curTime;
    uint iter = 0u, visits = 0u, lastAddress = 0xffffffffu;
    uint2 mask = uint2(0);
    bool isOccupy = false;
    int3 leafNode = int3(0);
    while (lev < 4u && iter <= maxIter && curTime < end)
    {
        visits++;
        float voxelSize = float(1u << (2u * lev)) * CELL;
        float3 nodePosition = floor(curRayPos / voxelSize);
        if (!all(isfinite(nodePosition)) || any(abs(nodePosition) >= float3(2147483520.0)))
            return float4(0, float(visits), 0, 4);
        // h/8 may move outside the real grid: treat padding as empty, never alias/wrap.
        int3 node = int3(nodePosition);
        uint4 info = gVVGILevelInfo[lev];
        uint3 group = uint3(max(node, int3(0))) / 4u;
        bool valid = all(node >= int3(0)) && all(group < info.xyz);
        uint bit = (uint(node.x) & 3u) + 4u * (uint(node.y) & 3u) + 16u * (uint(node.z) & 3u);
        uint address = valid ? info.w + 2u * ((group.z * info.y + group.y) * info.x + group.x) : 0xffffffffu;
        if (lastAddress != address)
            mask = valid ? uint2(vvgiMasks[address], vvgiMasks[address + 1u]) : uint2(0);
        lastAddress = address;
        float3 plane = (nodePosition + floorOffset) * voxelSize;
        float3 crossing = abs((plane - rayStart) * inverse);
        if (!all(isfinite(crossing))) return float4(0, float(visits), 0, 4);
        float closest = min(crossing.x, min(crossing.y, crossing.z));
        isOccupy = valid && (((select(mask.x, mask.y, bit >= 32u) >> (bit & 31u)) & 1u) != 0u);
        if (isOccupy && lev == 0u) { leafNode = node; break; }
        lev -= uint(isOccupy);
        tMax[lev] = isOccupy ? closest : tMax[lev];
        curTime = isOccupy ? curTime : closest + 1e-5;
        while (lev < 4u && curTime > tMax[lev]) lev++;
        // Preserve source's documented cell-skipping bias, including on descent.
        curRayPos = rayStart + dir * (curTime + CELL / 8.0);
        iter++;
    }
    bool hit = lev == 0u && iter <= maxIter && isOccupy;
    float resultT = offset + curTime + CELL / 8.0;
    // Keep the normal reference path unchanged; repair only out-of-segment hits.
    if (hit && resultT > secondaryTMax)
        return vvgiFiniteLeaf(rayStart, dir, leafNode, span, offset, visits);
    bool exhausted = !hit && iter > maxIter && lev < 4u && curTime < end;
    return float4(resultT, float(visits), hit ? 1.0 : 0.0, exhausted ? 2.0 : 0.0);
}
