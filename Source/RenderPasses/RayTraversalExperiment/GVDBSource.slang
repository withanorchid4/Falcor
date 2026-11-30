// NVIDIA(R) GVDB VOXELS
// Copyright 2017 NVIDIA Corporation
// SPDX-License-Identifier: Apache-2.0
// Original HDDA: Rama Hoetzlein (2017), Neil Bickford (2020).
// Slang storage/sampling port of cuda_gvdb_dda.cuh and
// cuda_gvdb_raycast.cuh::rayCast / raySurfaceVoxelBrick.
// See LICENSE-GVDB.txt. This is NOT the binary hierarchy adapter.
#ifndef GVDB_SOURCE_SLANG
#define GVDB_SOURCE_SLANG

// All positions/directions are in GVDB index coordinates, voxel boxes [i,i+1].
// Host: 1 <= top <= 4, node span = 8^(level+1), child span = 8^level.
// LevelInfo = (ceil(dims / nodeSpan).xyz, global node offset).
// Node IDs in child lists and the short stack are LEVEL-LOCAL IDs.
// Nodes: int4(origin.xyz, child list base). Masks: 16 uint32 per node.
// Children: packed active entries in ascending bit order in a reserved 512-slot
// segment per internal node. This implements USE_BITMASKS/countOn rank, not
// the alternate upstream uncompressed-child-list build configuration.
// Dense candidate allocation is only a storage concession: absent candidates
// have no active parent bit; padded space is never a fabricated active child.
cbuffer GVDBSourceCB
{
    uint3 gGVDBDims; uint gGVDBTopLevel;
    float gGVDBEpsilon; uint gGVDBBuildLevel; uint gGVDBWatchdogLimit; uint _gGVDBPad;
    uint4 gGVDBLevelInfo[5];
};
#ifndef GVDB_SOURCE_BUILD
StructuredBuffer<int4> gGVDBNodes;
StructuredBuffer<uint> gGVDBMasks;
StructuredBuffer<uint> gGVDBChildren;
#else
RWStructuredBuffer<int4> gGVDBNodes;
RWStructuredBuffer<uint> gGVDBMasks;
RWStructuredBuffer<uint> gGVDBChildren;
#endif
StructuredBuffer<uint> gOcc;
static const int GVDB_SOURCE_MAXLEV = 5;
static const int GVDB_SOURCE_MAX_ITER = 256;
static const float GVDB_SOURCE_NOHIT = 1.0e10f;

bool gvdbSourceOccupied(int3 p)
{
    // Only an atlas/threshold sampling interface replacement. Values are 0/1;
    // testing this bit equals tex3D<float>(voxel center) > SCN_THRESH for a
    // binary field with threshold strictly between 0 and 1. No filtered atlas,
    // color channel, depth buffer, or transfer function is provided here.
    if (any(p < 0) || any(uint3(p) >= gGVDBDims)) return false;
    uint i = (uint(p.z) * gGVDBDims.y + uint(p.y)) * gGVDBDims.x + uint(p.x);
    return ((gOcc[i >> 5u] >> (i & 31u)) & 1u) != 0u;
}
int4 gvdbSourceGetNode(int lev, int nodeid, out float3 vmin)
{
    int4 node = gGVDBNodes[gGVDBLevelInfo[lev].w + uint(nodeid)];
    vmin = float3(node.xyz);
    return node;
}
bool gvdbSourceIsBitOn(int lev, int nodeid, int b)
{
    // Memory-safety concession: upstream's <=res loop permits b >= 512.
    // Its raw pointer mask access is then outside the node mask (undefined,
    // possibly reading the next node). There is no defined result to preserve.
    // Keep the loop/p math unchanged; an out-of-mask bit is only inactive.
    if (b < 0 || b >= 512) return false;
    uint first = (gGVDBLevelInfo[lev].w + uint(nodeid)) * 16u;
    return (gGVDBMasks[first + (uint(b) >> 5u)] & (1u << (uint(b) & 31u))) != 0u;
}
int gvdbSourceGetChild(int lev, int nodeid, int4 node, int b)
{
    uint first = (gGVDBLevelInfo[lev].w + uint(nodeid)) * 16u;
    uint rank = 0u;
    for (uint w = 0u; w < (uint(b) >> 5u); ++w)
        rank += countbits(gGVDBMasks[first + w]);
    rank += countbits(gGVDBMasks[first + (uint(b) >> 5u)] & ((1u << (uint(b) & 31u)) - 1u));
    return int(gGVDBChildren[uint(node.w) + rank]);
}
float3 gvdbSourceRayBoxIntersect(float3 rpos, float3 rdir, float3 vmin, float3 vmax)
{
    float ht[8];
    ht[0] = (vmin.x - rpos.x) / rdir.x;
    ht[1] = (vmax.x - rpos.x) / rdir.x;
    ht[2] = (vmin.y - rpos.y) / rdir.y;
    ht[3] = (vmax.y - rpos.y) / rdir.y;
    ht[4] = (vmin.z - rpos.z) / rdir.z;
    ht[5] = (vmax.z - rpos.z) / rdir.z;
    ht[6] = max(max(min(ht[0], ht[1]), min(ht[2], ht[3])), min(ht[4], ht[5]));
    ht[7] = min(min(max(ht[0], ht[1]), max(ht[2], ht[3])), max(ht[4], ht[5]));
    ht[6] = ht[6] < 0 ? 0.0 : ht[6];
    return float3(ht[6], ht[7], (ht[7] < ht[6] || ht[7] < 0) ? GVDB_SOURCE_NOHIT : 0);
}
struct GVDBSourceHDDAState
{
    float3 pos;
    float3 dir;
    int3 pStep;
    float3 tDel;
    float3 t;
    int3 p;
    float3 tSide;
    int3 mask;
    [mutating] void SetFromRay(float3 startPos, float3 startDir, float3 startT)
    {
        pos = startPos;
        dir = startDir;
        pStep = int3(dir.x > 0 ? 1 : -1, dir.y > 0 ? 1 : -1, dir.z > 0 ? 1 : -1);
        t = startT;
    }
    [mutating] void Prepare(float3 vmin, float3 vdel)
    {
        tDel = abs(vdel / dir);
        float3 pFlt = (pos + t.x * dir - vmin) / vdel;
        tSide = ((floor(pFlt) - pFlt + 0.5f) * float3(pStep) + 0.5) * tDel + t.x;
        p = int3(floor(pFlt));
    }
    [mutating] void PrepareLeaf(float3 vmin)
    {
        tDel = abs(1.0f / dir);
        float3 pFlt = pos + t.x * dir - vmin;
        tSide = ((floor(pFlt) - pFlt + 0.5f) * float3(pStep) + 0.5) * tDel;
        p = int3(floor(pFlt));
    }
    [mutating] void Next()
    {
        mask.x = int((tSide.x < tSide.y) & (tSide.x <= tSide.z));
        mask.y = int((tSide.y < tSide.z) & (tSide.y <= tSide.x));
        mask.z = int((tSide.z < tSide.x) & (tSide.z <= tSide.y));
        t.y = mask.x != 0 ? tSide.x : (mask.y != 0 ? tSide.y : tSide.z);
    }
    [mutating] void Step()
    {
        t.x = t.y;
        tSide += float3(mask) * tDel;
        p += mask * pStep;
    }
};

// Diagnostics ONLY; none is used to repair HDDA state. A positive watchdog is
// the sole added safety exit (flags bit 4), and 0 disables it. visited counts
// main, leaf and ascent loop iterations. Original MAX_ITER exhaustion is bit 2.
struct GVDBSourceStats { uint visited; uint flag; };
bool gvdbSourceWatchdog(inout GVDBSourceStats stats)
{
    if (gGVDBWatchdogLimit != 0u && stats.visited >= gGVDBWatchdogLimit)
    {
        stats.flag |= 4u;
        return true;
    }
    ++stats.visited;
    return false;
}
void gvdbSourceRaySurfaceVoxelBrick(int nodeid, float3 t, float3 pos, float3 dir,
    inout float3 hit, inout float3 norm, inout float4 hclr, inout GVDBSourceStats stats)
{
    float3 vmin;
    int4 node = gvdbSourceGetNode(0, nodeid, vmin);
    GVDBSourceHDDAState dda;
    dda.SetFromRay(pos, dir, t);
    dda.PrepareLeaf(vmin);
    int iter;
    for (iter = 0; iter < GVDB_SOURCE_MAX_ITER
        && dda.p.x >= 0 && dda.p.y >= 0 && dda.p.z >= 0
        && dda.p.x < 8 && dda.p.y < 8 && dda.p.z < 8; iter++)
    {
        if (gvdbSourceWatchdog(stats)) return;
        if (gvdbSourceOccupied(node.xyz + dda.p))
        {
            vmin += float3(dda.p);
            dda.t = gvdbSourceRayBoxIntersect(pos, dir, vmin, vmin + 1);
            if (dda.t.z == GVDB_SOURCE_NOHIT)
            {
                hit.z = GVDB_SOURCE_NOHIT;
                continue;
            }
            hit = pos + dda.t.x * dir;
            float3 fromVoxelCenter = (hit - vmin) - 0.5f;
            fromVoxelCenter -= 0.01 * dir;
            float maxCoordinate = max(max(abs(fromVoxelCenter.x), abs(fromVoxelCenter.y)), abs(fromVoxelCenter.z));
            // copysign(1,x), including signed zero, as in the source.
            norm.x = abs(fromVoxelCenter.x) == maxCoordinate ? asfloat((asuint(fromVoxelCenter.x) & 0x80000000u) | 0x3f800000u) : 0.0f;
            norm.y = abs(fromVoxelCenter.y) == maxCoordinate ? asfloat((asuint(fromVoxelCenter.y) & 0x80000000u) | 0x3f800000u) : 0.0f;
            norm.z = abs(fromVoxelCenter.z) == maxCoordinate ? asfloat((asuint(fromVoxelCenter.z) & 0x80000000u) | 0x3f800000u) : 0.0f;
            // clr_chan == CHAN_UNDEF: leave hclr unchanged.
            return;
        }
        dda.Next();
        dda.Step();
    }
    if (iter == GVDB_SOURCE_MAX_ITER) stats.flag |= 2u;
}
void gvdbSourceRayCast(float3 pos, float3 dir, inout float3 hit, inout float3 norm,
    inout float4 clr, inout GVDBSourceStats stats)
{
    int nodeid[GVDB_SOURCE_MAXLEV];
    float tMax[GVDB_SOURCE_MAXLEV];
    int b;
    float3 vmin;
    int lev = int(gGVDBTopLevel);
    nodeid[lev] = 0;
    float3 tStart = gvdbSourceRayBoxIntersect(pos, dir, float3(0), float3(gGVDBDims));
    int4 node = gvdbSourceGetNode(lev, nodeid[lev], vmin);
    if (tStart.z == GVDB_SOURCE_NOHIT) return;
    tStart.x += gGVDBEpsilon;
    tMax[lev] = tStart.y - gGVDBEpsilon;
    int iter;
    GVDBSourceHDDAState dda;
    dda.SetFromRay(pos, dir, tStart);
    dda.Prepare(vmin, float3(1u << (3u * uint(lev))));
    // No depth buffer: upstream getRayDepthBufferMax returns INFINITY.
    const float tDepthIntersection = asfloat(0x7f800000u);
    for (iter = 0; iter < GVDB_SOURCE_MAX_ITER && lev > 0 && lev <= int(gGVDBTopLevel)
        && dda.p.x >= 0 && dda.p.y >= 0 && dda.p.z >= 0
        && dda.p.x <= 8 && dda.p.y <= 8 && dda.p.z <= 8; iter++)
    {
        if (gvdbSourceWatchdog(stats)) return;
        dda.Next();
        if (dda.t.x > tDepthIntersection)
        {
            hit.z = 0;
            return;
        }
        b = (((int(dda.p.z) << 3) + int(dda.p.y)) << 3) + int(dda.p.x);
        if (gvdbSourceIsBitOn(lev, nodeid[lev], b))
        {
            if (lev == 1)
            {
                nodeid[0] = gvdbSourceGetChild(lev, nodeid[lev], node, b);
                dda.t.x += gGVDBEpsilon;
                gvdbSourceRaySurfaceVoxelBrick(nodeid[0], dda.t, pos, dir, hit, norm, clr, stats);
                if ((stats.flag & 4u) != 0u) return; // outer watchdog only
                if (clr.w <= 0)
                {
                    clr.w = 0;
                    return;
                }
                if (hit.z != GVDB_SOURCE_NOHIT) return;
                dda.Step();
            }
            else
            {
                // getChild reads the parent before lev is decremented, exactly
                // as upstream's node pointer does (local stack IDs are explicit).
                int child = gvdbSourceGetChild(lev, nodeid[lev], node, b);
                lev--;
                nodeid[lev] = child;
                node = gvdbSourceGetNode(lev, nodeid[lev], vmin);
                dda.t.x += gGVDBEpsilon;
                tMax[lev] = dda.t.y - gGVDBEpsilon;
                dda.Prepare(vmin, float3(1u << (3u * uint(lev))));
            }
        }
        else
        {
            dda.Step();
        }
        // Memory-safety concession: check lev before indexing tMax. Upstream
        // tests tMax[lev] first after popping the root, reading an uninitialized
        // stack entry (or outside MAXLEV at top=4). For valid lev the condition
        // is identical; this is not coordinate ascent or a boundary repair.
        while (lev <= int(gGVDBTopLevel) && dda.t.x > tMax[lev])
        {
            if (gvdbSourceWatchdog(stats)) return;
            lev++;
            if (lev <= int(gGVDBTopLevel))
            {
                node = gvdbSourceGetNode(lev, nodeid[lev], vmin);
                dda.Prepare(vmin, float3(1u << (3u * uint(lev))));
            }
        }
    }
    if (iter == GVDB_SOURCE_MAX_ITER) stats.flag |= 2u;
}
#ifndef GVDB_SOURCE_BUILD
// World-space experiment wrapper. Include Common.slang before this file for
// BOX_MIN/CELL. rayCast itself is independent and strictly index-space.
// Keep direction unchanged: t/epsilon remain in index-distance units (for
// unit-length world directions); only the returned depth is multiplied by CELL.
// Return (depth, visited, hit, flags). flags bit 2 = original 256-iteration
// exhaustion, bit 4 = added outer watchdog, 0 = neither.
// A historical leaf exhaustion remains flagged even if a later brick hits.
float4 gvdbSourceTraverse(float3 pos, float3 dir)
{
    pos = (pos - BOX_MIN) / CELL;
    float3 hit = float3(0, 0, GVDB_SOURCE_NOHIT);
    float3 norm = float3(0);
    float4 clr = float4(1);
    GVDBSourceStats stats;
    stats.visited = 0u;
    stats.flag = 0u;
    gvdbSourceRayCast(pos, dir, hit, norm, clr, stats);
    bool hasHit = hit.z != GVDB_SOURCE_NOHIT;
    // Recover t using the largest direction component (output-only adapter).
    float3 ad = abs(dir);
    uint axis = ad.x >= ad.y && ad.x >= ad.z ? 0u : (ad.y >= ad.z ? 1u : 2u);
    float hitT = hasHit ? (hit[axis] - pos[axis]) / dir[axis] : 0.0f;
    return float4(hitT * CELL, float(stats.visited), hasHit ? 1.0f : 0.0f, float(stats.flag));
}
#endif // !GVDB_SOURCE_BUILD
#endif
