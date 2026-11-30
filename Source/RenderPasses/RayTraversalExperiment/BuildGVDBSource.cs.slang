// NVIDIA(R) GVDB VOXELS
// Copyright 2017 NVIDIA Corporation
// SPDX-License-Identifier: Apache-2.0
// Storage-only GPU builder for GVDBSource.slang. See LICENSE-GVDB.txt.
// This builder is new integration code, NOT an upstream GVDB topology builder.
// Native meanings retained: origins, 8^3 child masks, countOn-ranked child IDs.
#define GVDB_SOURCE_BUILD
#include "GVDBSource.slang"
RWStructuredBuffer<uint> gGVDBActive;

uint gvdbSourceCandidateCount(uint level)
{
    uint3 shape = gGVDBLevelInfo[level].xyz;
    return shape.x * shape.y * shape.z;
}
uint3 gvdbSourceCandidatePosition(uint id, uint3 shape)
{
    return uint3(id % shape.x, (id / shape.x) % shape.y, id / (shape.x * shape.y));
}
uint gvdbSourceCandidateIndex(uint3 p, uint3 shape)
{
    return (p.z * shape.y + p.y) * shape.x + p.x;
}

// Dispatch ceil(product(LevelInfo[0].xyz)/64), then UAV dependency barrier.
// Every allocated leaf is initialized, including inactive candidate nodes.
[numthreads(64, 1, 1)]
void buildGVDBLeaves(uint3 tid : SV_DispatchThreadID)
{
    uint id = tid.x;
    if (id >= gvdbSourceCandidateCount(0u)) return;
    uint globalID = gGVDBLevelInfo[0].w + id;
    uint3 origin = gvdbSourceCandidatePosition(id, gGVDBLevelInfo[0].xyz) * 8u;
    gGVDBNodes[globalID] = int4(int3(origin), -1);
    uint active = 0u;
    for (uint w = 0u; w < 16u; ++w)
    {
        uint bits = 0u;
        for (uint s = 0u; s < 32u; ++s)
        {
            uint b = w * 32u + s;
            uint3 p = origin + uint3(b & 7u, (b >> 3u) & 7u, b >> 6u);
            bits |= uint(gvdbSourceOccupied(int3(p))) << s;
        }
        gGVDBMasks[globalID * 16u + w] = bits;
        active |= bits;
    }
    gGVDBActive[globalID] = active != 0u ? 1u : 0u;
}

// For level=1..top: set gGVDBBuildLevel, dispatch
// ceil(product(LevelInfo[level].xyz)/64), UAV dependency barrier between levels.
// Host packs level node pools consecutively in ASCENDING level order starting
// at offset 0. Children capacity = (totalNodes - leafNodes)*512 uint32 entries.
// Each internal node owns 512 slots but only its first popcount(mask) entries
// are live; entries are sorted by bit index, exactly the rank used by getChild.
// No atomic allocation and no second-pass compaction are necessary.
[numthreads(64, 1, 1)]
void buildGVDBInternal(uint3 tid : SV_DispatchThreadID)
{
    uint level = gGVDBBuildLevel;
    uint id = tid.x;
    if (id >= gvdbSourceCandidateCount(level)) return;
    uint globalID = gGVDBLevelInfo[level].w + id;
    uint3 nodePos = gvdbSourceCandidatePosition(id, gGVDBLevelInfo[level].xyz);
    uint3 origin = nodePos * (1u << (3u * (level + 1u)));
    uint childBase = (globalID - gvdbSourceCandidateCount(0u)) * 512u;
    gGVDBNodes[globalID] = int4(int3(origin), int(childBase));
    uint3 childShape = gGVDBLevelInfo[level - 1u].xyz;
    uint childOffset = gGVDBLevelInfo[level - 1u].w;
    uint rank = 0u;
    for (uint w = 0u; w < 16u; ++w)
    {
        uint bits = 0u;
        for (uint s = 0u; s < 32u; ++s)
        {
            uint b = w * 32u + s;
            uint3 p = nodePos * 8u + uint3(b & 7u, (b >> 3u) & 7u, b >> 6u);
            // Padding is omitted sparse topology, not a traversal correction.
            if (all(p < childShape))
            {
                uint child = gvdbSourceCandidateIndex(p, childShape);
                if (gGVDBActive[childOffset + child] != 0u)
                {
                    bits |= 1u << s;
                    gGVDBChildren[childBase + rank] = child;
                    ++rank;
                }
            }
        }
        gGVDBMasks[globalID * 16u + w] = bits;
    }
    gGVDBActive[globalID] = rank != 0u ? 1u : 0u;
}
