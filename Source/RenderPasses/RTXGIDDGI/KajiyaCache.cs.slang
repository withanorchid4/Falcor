// Embark kajiya 9fdec0f ircache lifecycle port. Copyright (c) 2019 Embark Studios.
// MIT notice in external/kajiya/LICENSE-MIT. Falcor stages serialize native write_no_sync passes.
#include "KajiyaCache.slang"
RWByteAddressBuffer gKjGridNext;
RWStructuredBuffer<uint> gKjOccupancy, gKjBlockSums;
void kjRelease(uint e)
{
    gKjLife[e]=KJ_RECYCLED; gKjReady[e]=0u;
    for(uint j=0u;j<3u;++j) gKjSH[e*3u+j]=0.f;
    uint previous; gKjMeta.InterlockedAdd(12u,0xffffffffu,previous);
    gKjPool[previous-1u]=e;
}
[numthreads(64,1,1)]
void initialize(uint i:SV_DispatchThreadID)
{
    if(i<KJ_CAPACITY) { gKjPool[i]=i; gKjLife[i]=KJ_RECYCLED; }
}
[numthreads(32,1,1)]
void scroll(uint3 p:SV_DispatchThreadID)
{
    uint c=p.z/32u; uint3 dst=uint3(p.xy,p.z%32u);
    uint di=kjCellIndex(dst,c); int3 delta=gKjScroll[c].xyz;
    if(!all(uint3(int3(dst)-delta)<32u))
    {
        uint2 m=gKjGrid.Load2(di*8u); if((m.y&1u)!=0u) kjRelease(m.x);
    }
    uint3 src=uint3(int3(dst)+delta);
    if(all(src<32u))
    {
        uint2 m=gKjGrid.Load2(kjCellIndex(src,c)*8u);
        gKjGridNext.Store2(di*8u,m);
        if((m.y&1u)!=0u) gKjCell[m.x]=di;
    }
    else gKjGridNext.Store2(di*8u,uint2(0u));
}
[numthreads(64,1,1)]
void age(uint e:SV_DispatchThreadID)
{
    uint high=gKjMeta.Load(8u);
    if(e<high)
    {
        uint life=gKjLife[e];
        if(life!=KJ_RECYCLED)
        {
            if(life+1u<12u) { gKjLife[e]=life+1u; gKjGrid.InterlockedAnd(gKjCell[e]*8u+4u,~2u); }
            else { kjRelease(e); gKjGrid.InterlockedAnd(gKjCell[e]*8u+4u,~3u); }
        }
        gKjSpatial[e]=gKjProposal[e]; gKjVotes[e]=0u;
    }
    else gKjSpatial[e]=0.f;
    gKjOccupancy[e]=(e<high && gKjLife[e]<12u)?1u:0u;
}
// Stable exclusive scan, equivalent compact ordering to the native scan helper.
// Separate block and block-sum dispatches avoid a global single-group serial pool loop.
groupshared uint scanValues[256];
[numthreads(256,1,1)]
void scanBlocks(uint3 tid:SV_DispatchThreadID,uint3 lid:SV_GroupThreadID,uint3 gid:SV_GroupID)
{
    uint x=gKjOccupancy[tid.x]; scanValues[lid.x]=x; GroupMemoryBarrierWithGroupSync();
    for(uint offset=1u;offset<256u;offset*=2u)
    {
        uint v=lid.x>=offset?scanValues[lid.x-offset]:0u;
        GroupMemoryBarrierWithGroupSync(); scanValues[lid.x]+=v; GroupMemoryBarrierWithGroupSync();
    }
    gKjOccupancy[tid.x]=scanValues[lid.x]-x;
    if(lid.x==255u) gKjBlockSums[gid.x]=scanValues[255];
}
[numthreads(256,1,1)]
void scanSums(uint i:SV_GroupThreadID)
{
    uint x=gKjBlockSums[i]; scanValues[i]=x; GroupMemoryBarrierWithGroupSync();
    for(uint offset=1u;offset<256u;offset*=2u)
    {
        uint v=i>=offset?scanValues[i-offset]:0u;
        GroupMemoryBarrierWithGroupSync(); scanValues[i]+=v; GroupMemoryBarrierWithGroupSync();
    }
    gKjBlockSums[i]=scanValues[i]-x;
    if(i==255u) gKjMeta.Store(0u,scanValues[i]);
}
[numthreads(64,1,1)]
void compact(uint e:SV_DispatchThreadID)
{
    if(e<gKjMeta.Load(8u) && gKjLife[e]<12u) gKjActive[gKjOccupancy[e]+gKjBlockSums[e/256u]]=e;
}
[numthreads(64,1,1)]
void resetEntries(uint i:SV_DispatchThreadID)
{
    if(i>=gKjMeta.Load(0u))return;
    uint e=gKjActive[i];
    // Explicit ready is necessary: a ready black entry is not a cold entry.
    if(gKjReady[e]==0u) for(uint j=0u;j<64u;++j)gKjAux[e*64u+j]=0.f;
}
[numthreads(64,1,1)]
void sumIrradiance(uint i:SV_DispatchThreadID)
{
    if(i>=gKjMeta.Load(0u))return;
    uint e=gKjActive[i];
    // Untraced entries must neither publish cold black nor re-blend stale samples.
    // Age/compaction still advance every frame; stride1 selects every entry.
    if(!kjUpdateSelected(e))return;
    float4 r=0.f,g=0.f,b=0.f; float count=0.f;
    for(uint bin=0u;bin<16u;++bin)
    {
        uint a=e*64u+bin; KjReservoir reservoir=kjReservoir(gKjAux[a]);
        float3 direction=kjDirection(reservoir.payload);
        float4 v=gKjAux[a+16u];
        float4 sh=float4(.282095f,direction*.488603f)*4.f;
        r+=sh*v.r*v.w; g+=sh*v.g*v.w; b+=sh*v.b*v.w;
        count+=v.w>0.f?1.f:0.f;
    }
    float scale=1.f/max(1.f,count); r*=scale;g*=scale;b*=scale;
    if(!all(isfinite(r)) || !all(isfinite(g)) || !all(isfinite(b)))
    {
#if KAJIYA_DIAGNOSTICS
        InterlockedAdd(gKjStats[3],1u);
#endif
        return;
    }
    bool cold=gKjReady[e]==0u;
    gKjSH[e*3u]=cold?r:lerp(gKjSH[e*3u],r,.25f);
    gKjSH[e*3u+1u]=cold?g:lerp(gKjSH[e*3u+1u],g,.25f);
    gKjSH[e*3u+2u]=cold?b:lerp(gKjSH[e*3u+2u],b,.25f);
    gKjReady[e]=1u;
#if KAJIYA_DIAGNOSTICS
    InterlockedAdd(gKjStats[4],1u);
#endif
}
