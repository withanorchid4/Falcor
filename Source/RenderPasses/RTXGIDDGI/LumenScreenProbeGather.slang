// Adapted from UE 5.9 Engine/Shaders/Private/Lumen/LumenScreenProbe*.usf/.ush.
// Copyright Epic Games, Inc. All Rights Reserved. Unreal Engine licensed source.
// Falcor triangle/material/resource bridge and fixed-depth comparison seam.
// See docs/LumenScreenProbeGather.md for source mapping and deliberate exclusions.
#if LUMEN_SCREEN_PROBE_GATHER
struct LspProbe
{
    float3 position; float depth;
    float3 normal; uint valid;
    uint2 pixel; uint2 padding;
};
cbuffer LumenScreenProbeCB
{
    uint2 gLspGrid;
    uint gLspCapacity, gLspAdaptiveCapacity;
    uint gLspFrame, gLspValid, gLspSpatialPass;
    bool gLspScreenHistoryValid;
    bool gLspAOEnabled;
    bool gLspStochasticInterpolation, gLspReconstructionJitter;
    float gLspTemporalMaxFrames;
    float4x4 gLspPreviousViewProj;
    float4x4 gLspPreviousView;
};
RWStructuredBuffer<LspProbe> gLspProbes;
StructuredBuffer<LspProbe> gLspPreviousProbes;
RWStructuredBuffer<uint> gLspMasks, gLspHeaders, gLspIndices, gLspCounters;
RWStructuredBuffer<float4> gLspBRDF;
RWStructuredBuffer<uint4> gLspDispatchArgs;
RWStructuredBuffer<uint> gLspDisocclusion, gLspTraceMoving;
RWStructuredBuffer<float> gLspMoving;
RWTexture2D<float3> gLspIrradianceOut;
Texture2D<float3> gLspIrradiance;
RWStructuredBuffer<uint> gLspRayInfo;
RWStructuredBuffer<float4> gLspTraces;
StructuredBuffer<float4> gLspRadiance;
RWStructuredBuffer<float4> gLspRadianceOut;
StructuredBuffer<float4> gLspHistoryRadiance;
RWStructuredBuffer<float4> gLspSH;
Texture2D<float4> gLspBlueNoise;
Texture2D<float2> gLspMotion;
#if LSP_WORLD_MOTION
Texture2D<float4> gLspMotionW;
#endif
RWTexture2D<float4> gLspResolved;
Texture2D<float4> gLspLightingHistory, gLspGeometryHistory;
RWTexture2D<float4> gLspLightingOut, gLspGeometryOut;
RWTexture2D<float4> gLspShortAO,gLspAOFull;
Texture2D<float4> gLspAOHistory;
RWTexture2D<float4> gLspAOOut;

uint lspUniformCount() { return gLspGrid.x * gLspGrid.y; }
uint lspCount() { return lspUniformCount() + min(gLspCounters[0], gLspAdaptiveCapacity); }
uint lspIndex(uint2 p) { return p.x + p.y * gLspGrid.x; }
uint2 lspCoord(uint i) { return uint2(i % gLspGrid.x, i / gLspGrid.x); }
// Uniform probe pixels are clamped for GBuffer access. Keep their atlas tile
// identity even when the jittered last tile lies outside the viewport.
uint2 lspProbeTile(uint i, LspProbe p)
{
    if (i < lspUniformCount()) return lspCoord(i);
    return uint2(max(int2(p.pixel)-int2(lspJitter(gLspFrame)),0))/16u;
}
float2 lspHammersley(uint i, uint n, uint2 random)
{
    return float2(frac(float(i) / n + float(random.x) / 65536.f), float((reversebits(i) >> 16) ^ random.y) / 65536.f);
}
uint2 lspJitter(uint frame) { return uint2(lspHammersley(frame & 7u, 8u, uint2(0)) * 16.f); }
uint2 lspPCG(uint2 p)
{
    uint3 v = uint3(p, gLspFrame & 7u) * 1664525u + 1013904223u;
    v.x += v.y*v.z; v.y += v.z*v.x; v.z += v.x*v.y;
    v.x += v.y*v.z; v.y += v.z*v.x; v.z += v.x*v.y;
    return v.xy >> 16u;
}
float2 lspNoise(uint2 p, uint frame)
{
    return gLspBlueNoise.Load(int3(p.x & 127u, (p.y & 127u) + (frame & 63u)*128u, 0)).xy;
}
// Clarberg equal-area mapping, MonteCarlo.ush::EquiAreaSphericalMapping.
float3 lspDirection(float2 uv)
{
    uv = uv*2.f-1.f;
    float d = 1.f-abs(uv.x)-abs(uv.y), r = 1.f-abs(d);
    float phi = r == 0.f ? 0.f : (M_PI*.25f)*((abs(uv.y)-abs(uv.x))/r+1.f);
    float f = r*sqrt(max(0.f,2.f-r*r));
    return float3(f*sign(uv.x)*abs(cos(phi)), f*sign(uv.y)*abs(sin(phi)), sign(d)*(1.f-r*r));
}
void lspBasis(float3 n, out float sh[9])
{
    sh[0]=.282095f; sh[1]=-.488603f*n.y; sh[2]=.488603f*n.z; sh[3]=-.488603f*n.x;
    sh[4]=1.092548f*n.x*n.y; sh[5]=-1.092548f*n.y*n.z;
    sh[6]=.315392f*(3.f*n.z*n.z-1.f); sh[7]=-1.092548f*n.x*n.z;
    sh[8]=.546274f*(n.x*n.x-n.y*n.y);
}
float lspBand(uint j) { return j==0 ? M_PI : j<4 ? 2.f*M_PI/3.f : M_PI*.25f; }
bool lspSurface(uint2 pixel, out ShadingData sd)
{
    sd = {};
    if (any(pixel >= gFrameDim)) return false;
    HitInfo h = HitInfo(gVBuffer[pixel]);
    if (!h.isValid()) return false;
    sd = loadTriangleSurface(h, primaryRayDirection(pixel));
    return validSurface(sd);
}
LspProbe lspLoadProbe(uint2 pixel)
{
    LspProbe p = {}; p.pixel = pixel;
    ShadingData sd;
    if (lspSurface(pixel, sd))
    {
        let m = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f), primaryMaterialHints());
        p.position=sd.posW; p.normal=m.getProperties(sd).guideNormal;
        // UE SceneDepth is positive view-space depth, not distance to the eye.
        p.depth=abs(mul(gScene.camera.data.viewMat, float4(sd.posW,1.f)).z);
        p.valid=1u;
    }
    return p;
}
float2 lspPlaneWeight(LspProbe target, LspProbe probe)
{
    float relative = dot(probe.position-target.position,target.normal)/max(target.depth,1e-5f);
    return probe.valid ? exp2(float2(-10000.f,-1000.f)*relative*relative) : float2(0.f);
}
uint2 lspCornerBase(float2 pixel, uint frame)
{
    float2 coord = clamp(pixel-float2(lspJitter(frame)), 0.f, float2(gFrameDim)-1.f);
    return min(uint2(coord)/16u, gLspGrid-2u);
}
void lspWeights(LspProbe p, bool adaptive, out uint probes[4], out float4 weights, out float4 fallback, float2 noiseOffset = float2(0.f))
{
    uint2 base = lspCornerBase(float2(p.pixel)+noiseOffset,gLspFrame);
    float2 f=saturate((clamp(float2(p.pixel)+noiseOffset-float2(lspJitter(gLspFrame)),0.f,float2(gFrameDim)-1.f)-float2(base*16u)+1.f)/18.f);
    float4 bilinear=float4((1-f.x)*(1-f.y),f.x*(1-f.y),(1-f.x)*f.y,f.x*f.y);
    weights=0.f; fallback=0.f;
    [unroll] for(uint c=0;c<4;++c)
    {
        uint tile=lspIndex(base+uint2(c&1u,c>>1u)); probes[c]=tile;
        float2 w=lspPlaneWeight(p,gLspProbes[tile])*bilinear[c];
        if(adaptive && w.x<.01f)
        {
            for(uint k=0;k<gLspHeaders[tile];++k)
            {
                uint i=gLspIndices[tile*8u+k];
                LspProbe neighbor=gLspProbes[i];
                float2 dist=abs(float2(neighbor.pixel)-float2(p.pixel));
                float2 nw=lspPlaneWeight(p,neighbor)*(1.f-saturate(min(dist.x,dist.y)/16.f));
                if(nw.x>w.x) { probes[c]=i; w=nw; }
            }
        }
        weights[c]=w.x; fallback[c]=w.y;
    }
}
uint2 lspAdaptivePixel(uint2 tile,uint sample)
{
    return tile*16u+lspJitter(gLspFrame)+uint2(lspHammersley(sample,8u,lspPCG(tile))*16.f);
}
[numthreads(8,8,1)]
void lspPlace(uint3 id:SV_DispatchThreadID)
{
    if(any(id.xy>=gLspGrid)) return;
    uint i=lspIndex(id.xy);
    gLspProbes[i]=lspLoadProbe(min(id.xy*16u+lspJitter(gLspFrame),gFrameDim-1u));
    gLspHeaders[i]=0u; gLspMasks[i]=0u;
}
[numthreads(64,1,1)]
void lspMark(uint3 id:SV_DispatchThreadID)
{
    uint tileIndex=id.x/8u, sample=id.x&7u;
    if(tileIndex>=lspUniformCount()) return;
    uint2 tile=lspCoord(tileIndex);
    LspProbe p=lspLoadProbe(lspAdaptivePixel(tile,sample));
    if(!p.valid) return;
    uint indices[4]; float4 w,fallback;
    lspWeights(p,false,indices,w,fallback);
    if(dot(w,float4(1.f))<.01f) InterlockedOr(gLspMasks[tileIndex],1u<<sample);
}
groupshared uint lspSpawnCount,lspSpawnBase;
[numthreads(64,1,1)]
void lspSpawn(uint3 id:SV_DispatchThreadID,uint lane:SV_GroupIndex)
{
    if(lane==0u) lspSpawnCount=0u;
    GroupMemoryBarrierWithGroupSync();
    uint tileIndex=id.x/8u, k=id.x&7u;
    uint2 tile=lspCoord(tileIndex);
    bool place=false; LspProbe p={};
    if(tileIndex<lspUniformCount() && (gLspMasks[tileIndex]&(1u<<k))!=0u)
    {
        p=lspLoadProbe(lspAdaptivePixel(tile,k)); place=true;
        uint2 base=lspCornerBase(p.pixel,gLspFrame); float4 coverage=0.f;
        for(uint c=0;c<4 && place;++c)
        {
            uint2 corner=base+uint2(c&1u,c>>1u);
            uint preceding=gLspMasks[lspIndex(corner)]&((1u<<k)-1u);
            while(preceding!=0u)
            {
                uint sample=firstbitlow(preceding); preceding&=preceding-1u;
                LspProbe n=lspLoadProbe(lspAdaptivePixel(corner,sample));
                float2 d=abs(float2(n.pixel)-float2(p.pixel));
                coverage[c]=max(coverage[c],lspPlaneWeight(p,n).x*(1.f-saturate(min(d.x,d.y)/16.f)));
                if(dot(coverage,float4(1.f))>=.01f) { place=false; break; }
            }
        }
    }
    uint local=0u; if(place) InterlockedAdd(lspSpawnCount,1u,local);
    GroupMemoryBarrierWithGroupSync();
    if(lane==0u) InterlockedAdd(gLspCounters[0],lspSpawnCount,lspSpawnBase);
    GroupMemoryBarrierWithGroupSync();
    if(place)
    {
        uint slot=lspSpawnBase+local;
        if(slot>=gLspAdaptiveCapacity) InterlockedAdd(gLspCounters[1],1u);
        else
        {
            uint i=lspUniformCount()+slot, list;
            gLspProbes[i]=p; InterlockedAdd(gLspHeaders[tileIndex],1u,list);
            gLspIndices[tileIndex*8u+list]=i;
        }
    }
}
groupshared float lspSharedSH[64][9];
groupshared float3 lspSharedRGB[64];
groupshared uint lspSharedValid[64];
groupshared uint lspSharedDisoccluded[64];
float lspHistoryFrameCount(LspProbe p);
// Probe screen-data BRDF is averaged over compatible receiver normals, rather
// than assuming every receiver shares the representative probe's normal.
[numthreads(64,1,1)]
void lspScreenData(uint3 group:SV_GroupID,uint lane:SV_GroupIndex)
{
    uint i=group.x+group.y*gLspGrid.x; if(i>=lspCount()) return;
    LspProbe p=gLspProbes[i];
    int2 offset=int2((float2(lane&7u,lane>>3u)+.5f)*4.f-16.f);
    if(lane==36u) offset=0;
    LspProbe n=lspLoadProbe(uint2(clamp(int2(p.pixel)+offset,int2(0),int2(gFrameDim)-1)));
    // GatherScreenData measures the receiver plane relative to PROBE depth;
    // interpolation elsewhere intentionally uses receiver depth instead.
    float relative=dot(p.position-n.position,n.normal)/max(p.depth,1e-5f);
    bool accepted=p.valid && n.valid && (exp2(-10000.f*relative*relative)>.01f || lane==36u);
    float basis[9]; lspBasis(n.normal,basis);
    lspSharedValid[lane]=accepted?1u:0u;
    lspSharedDisoccluded[lane]=accepted && lspHistoryFrameCount(n)<4.f?1u:0u;
    [unroll] for(uint j=0;j<9;++j) lspSharedSH[lane][j]=accepted?basis[j]*lspBand(j):0.f;
    GroupMemoryBarrierWithGroupSync();
    for(uint step=32;step>0;step>>=1)
    {
        if(lane<step)
        {
            lspSharedValid[lane]+=lspSharedValid[lane+step];
            lspSharedDisoccluded[lane]+=lspSharedDisoccluded[lane+step];
            [unroll] for(uint j=0;j<9;++j) lspSharedSH[lane][j]+=lspSharedSH[lane+step][j];
        }
        GroupMemoryBarrierWithGroupSync();
    }
    if(lane==0u) gLspDisocclusion[i]=float(lspSharedDisoccluded[0])>=float(lspSharedValid[0])*.4f?1u:0u;
    if(lane<9u) gLspBRDF[i*9u+lane]=float4(lspSharedSH[0][lane]/max(float(lspSharedValid[0]),1.f),0.f,0.f,0.f);
}
float3 lspPreviousPosition(LspProbe p)
{
#if LSP_WORLD_MOTION
    return p.position+gLspMotionW[p.pixel].xyz;
#else
    return gScene.getPrevPosW(HitInfo(gVBuffer[p.pixel]));
#endif
}
float2 lspPreviousUV(LspProbe p)
{
#if RESTIR_MOTION
    return (float2(p.pixel)+.5f)/float2(gFrameDim)+gLspMotion[p.pixel];
#else
    float4 clip=mul(gLspPreviousViewProj,float4(lspPreviousPosition(p),1.f));
    return clip.w>0.f?clip.xy/clip.w*float2(.5f,-.5f)+.5f:float2(-1.f);
#endif
}
bool lspHistoryTapValid(LspProbe p, float4 geometry)
{
    float predictedDepth=abs(mul(gLspPreviousView,float4(lspPreviousPosition(p),1.f)).z);
    float historyDepth=abs(mul(gLspPreviousView,float4(geometry.xyz,1.f)).z);
    return geometry.w>0.f && abs(historyDepth-predictedDepth)<max(predictedDepth*.01f,1e-5f);
}
float lspHistoryFrameCount(LspProbe p)
{
    if(!gLspScreenHistoryValid || !p.valid) return 0.f;
    float2 uv=lspPreviousUV(p);
    if(any(uv<0.f) || any(uv>=1.f)) return 0.f;
    float2 coord=uv*float2(gFrameDim)-.5f,f=frac(coord); int2 base=int2(floor(coord));
    float sum=0.f,weight=0.f;
    for(uint c=0;c<4;++c)
    {
        int2 q=base+int2(c&1u,c>>1u);
        if(any(q<0)||any(q>=int2(gFrameDim))) continue;
        if(!lspHistoryTapValid(p,gLspGeometryHistory[q])) continue;
        float w=((c&1u)?f.x:1.f-f.x)*((c&2u)?f.y:1.f-f.y);
        sum+=(gLspLightingHistory[q].w+1.f)*w;weight+=w;
    }
    return weight>1e-5f?sum/weight:0.f;
}
[numthreads(1,1,1)]
void lspBuildArgs(uint3 id:SV_DispatchThreadID)
{
    gLspDispatchArgs[0]=uint4(gLspGrid.x,(lspCount()+gLspGrid.x-1u)/gLspGrid.x,1u,0u);
}
bool lspHistoryCoordinates(LspProbe p,out int2 base)
{
    float2 uv=lspPreviousUV(p);
    base=int2(floor((uv*float2(gFrameDim)-.5f-float2(lspJitter(gLspFrame-1u)))/16.f));
    return gLspValid && all(uv>=0.f) && all(uv<1.f);
}
float3 lspHistoryLighting(LspProbe p,uint texel)
{
    int2 base; if(!lspHistoryCoordinates(p,base)) return float3(1.f);
    float3 sum=0.f; float weight=0.f;
    for(uint c=0;c<4;++c)
    {
        int2 coord=clamp(base+int2(c&1u,c>>1u),int2(0),int2(gLspGrid)-1);
        uint i=lspIndex(uint2(coord));
        LspProbe h=gLspPreviousProbes[i];
        if(lspPlaneWeight(p,h).x>.1f)
        {
            sum+=gLspHistoryRadiance[i*64u+texel].rgb; weight+=1.f;
        }
    }
    // With no world radiance cache the native lighting-PDF fallback is white.
    return weight>=4.f ? sum/weight : float3(1.f);
}
groupshared uint lspSortedInfo[128];
groupshared float lspSortedPDF[128];
groupshared uint lspSubdivide;
groupshared float lspLightingPDF[64];
groupshared float lspPDFSum[64];
[numthreads(64,1,1)]
void lspImportance(uint3 group:SV_GroupID,uint lane:SV_GroupIndex)
{
    uint i=group.x+group.y*gLspGrid.x; if(i>=lspCount()) return;
    LspProbe p=gLspProbes[i];
    float3 incoming=lspHistoryLighting(p,lane);
    lspLightingPDF[lane]=dot(incoming,float3(.2126f,.7152f,.0722f));
    lspPDFSum[lane]=lspLightingPDF[lane];
    GroupMemoryBarrierWithGroupSync();
    for(uint step=32u;step>0u;step>>=1u)
    {
        if(lane<step) lspPDFSum[lane]+=lspPDFSum[lane+step];
        GroupMemoryBarrierWithGroupSync();
    }
    float total=lspPDFSum[0];
    float b[9]; lspBasis(lspDirection((float2(lane&7u,lane>>3u)+.5f)/8.f),b);
    float pdf=0.f;
    [unroll] for(uint j=0;j<9;++j) pdf+=b[j]*gLspBRDF[i*9u+j].x;
    pdf=max(pdf,0.f);
    bool brdfAccepted=pdf>=.1f;
    pdf*=lspLightingPDF[lane]/max(total,.0001f)*64.f;
    if(brdfAccepted) pdf=max(pdf,.1f);
    lspSortedInfo[lane]=(lane&7u)|((lane>>3u)<<6u)|(1u<<12u);
    lspSortedPDF[lane]=pdf;
    if(lane==0u) lspSubdivide=0u;
    GroupMemoryBarrierWithGroupSync();
    uint rank=0u;
    for(uint j=0;j<64;++j) if(lspSortedPDF[j]<pdf || (lspSortedPDF[j]==pdf && j>lane)) ++rank;
    lspSortedInfo[64u+rank]=lspSortedInfo[lane]; lspSortedPDF[64u+rank]=pdf;
    GroupMemoryBarrierWithGroupSync();
    uint merge=lane/3u, component=lane%3u;
    uint high=63u-merge, low=merge*3u+2u;
    if(low<high && lspSortedPDF[64u+low]<.1f)
    {
        uint original=lspSortedInfo[64u+high];
        uint2 xy=uint2(original&63u,(original>>6u)&63u)*2u+uint2((component+1u)%2u,(component+1u)/2u);
        lspSortedInfo[64u+lane]=xy.x|(xy.y<<6u);
        if(component==0u) InterlockedAdd(lspSubdivide,1u);
    }
    GroupMemoryBarrierWithGroupSync();
    if(lane<lspSubdivide)
    {
        uint original=lspSortedInfo[127u-lane];
        uint2 xy=uint2(original&63u,(original>>6u)&63u)*2u;
        lspSortedInfo[127u-lane]=xy.x|(xy.y<<6u);
    }
    GroupMemoryBarrierWithGroupSync();
    gLspRayInfo[i*64u+lane]=lspSortedInfo[64u+lane];
}
[shader("raygeneration")]
void lspTrace()
{
    uint2 launch=DispatchRaysIndex().xy; uint i=launch.x, lane=launch.y;
    if(i>=lspCount()) return;
    LspProbe p=gLspProbes[i];
    if(!p.valid) { gLspTraces[i*64u+lane]=float4(0.f,0.f,0.f,-1.f); gLspTraceMoving[i*64u+lane]=0u; return; }
    uint info=gLspRayInfo[i*64u+lane];
    uint resolution=16u>>((info>>12u)&15u);
    uint2 xy=uint2(info&63u,(info>>6u)&63u);
    uint2 tile=lspProbeTile(i,p);
    float3 direction=lspDirection((float2(xy)+lspNoise(tile,gLspFrame&7u))/float(resolution));
    // The same triangle visibility and alpha testing as RTDGI. Bias uses the
    // geometric normal of the receiver, not a normal-mapped direction.
    ShadingData a=loadTriangleSurface(HitInfo(gVBuffer[p.pixel]),primaryRayDirection(p.pixel));
    RayDesc ray; ray.Origin=computeRayOrigin(p.position,a.getOrientedFaceNormal());
    ray.Direction=direction; ray.TMin=0.f; ray.TMax=1e4f;
    gLspTraceMoving[i*64u+lane]=0u;
    ProbeRayPayload payload={}; payload.hitT=-1.f;
    fgCountRay(0u);
    TraceRay(gScene.rtAccel,RAY_FLAG_NONE,0xff,0,rayTypeCount,0,ray,payload);
    float3 radiance=0.f; float distance=65504.f;
    if(payload.hitT<0.f) radiance=evaluateProbeMiss(direction);
    else
    {
        distance=payload.hitT;
        ShadingData b=loadTriangleSurface(HitInfo(payload.hit),direction);
        SampleGenerator sg=SampleGenerator(p.pixel,gFrameCount*64u+lane);
        if(validSurface(b))
        {
            radiance=commonGatherHitRadiance(ray.Origin,b,direction,distance,sg);
            float primarySpeed=length(p.position-lspPreviousPosition(p));
            float hitSpeed=length(b.posW-gScene.getPrevPosW(HitInfo(payload.hit)));
            gLspTraceMoving[i*64u+lane]=abs(primarySpeed-hitSpeed)/max(p.depth,1.f)>.005f?1u:0u;
        }
    }
    gLspTraces[i*64u+lane]=float4(finiteRadiance(radiance,3u),distance);
}
groupshared uint lspAccum[64][5];
int2 lspWrap(int2 p)
{
    // OctahedralMapWrapBorder for an 8x8 interior and a one-texel border.
    if(p.x<0) { p.x=-p.x-1; p.y=7-p.y; }
    else if(p.x>7) { p.x=15-p.x; p.y=7-p.y; }
    if(p.y<0) { p.y=-p.y-1; p.x=7-p.x; }
    else if(p.y>7) { p.y=15-p.y; p.x=7-p.x; }
    return clamp(p,0,7);
}
// LumenShortRangeAOHardwareRayTracing.usf opaque path: 4 cosine visibility
// rays at half resolution. These rays never evaluate or cache radiance.
uint2 lspAOPixel(uint2 p)
{
    uint phase=gLspFrame&3u;
    return min(p*2u+uint2(phase&1u,phase>>1u),gFrameDim-1u);
}
[shader("raygeneration")]
void lspShortAO()
{
    uint2 pixel=DispatchRaysIndex().xy;
    LspProbe p=lspLoadProbe(lspAOPixel(pixel));
    if(!p.valid) { gLspShortAO[pixel]=float4(0.f,0.f,0.f,1.f); return; }
    float3 t=normalize(cross(abs(p.normal.z)<.999f?float3(0,0,1):float3(0,1,0),p.normal));
    float3 b=cross(p.normal,t), unoccluded=0.f,bent=0.f;
    // MaxScreenTraceFraction.x=32/width; UE projection multiplier is depth/proj[0][0].
    float distance=(64.f/float(gFrameDim.x))*p.depth/abs(gScene.camera.data.projMat[0][0]);
    ShadingData sd=loadTriangleSurface(HitInfo(gVBuffer[p.pixel]),primaryRayDirection(p.pixel));
    float3 cameraVector=p.position-gScene.camera.getPosition();
    float cameraDistance=length(cameraVector);
    float bias=max(cameraDistance*1e-4f,.001f); // UE .1 cm in a meter-based scene.
    float3 cameraOffset=cameraVector/max(cameraDistance,1e-5f)*bias;
    for(uint k=0;k<4;++k)
    {
        float2 u=lspNoise(p.pixel,gLspFrame*4u+k);
        float r=sqrt(u.x),phi=2.f*M_PI*u.y;
        float3 direction=t*(r*cos(phi))+b*(r*sin(phi))+p.normal*sqrt(1.f-u.x);
        float normalBias=lerp(max(.0001f,bias),.0001f,saturate(dot(p.normal,direction)));
        float3 origin=p.position-cameraOffset+p.normal*normalBias;
        bool visible=traceShadow(origin,direction,max(distance,1e-5f),6u);
        unoccluded+=direction;bent+=direction*(visible?1.f:0.f);
    }
    bent/=max(length(unoccluded),1e-5f);
    // UE temporal unpacks bent direction and AO length before filtering.
    // Averaging length-carrying vectors would darken even fully visible samples.
    float ao=length(bent);
    gLspShortAO[pixel]=float4(bent/max(ao,1e-5f),ao);
}
float4 lspReadAO(uint2 pixel,LspProbe p)
{
    uint2 halfDim=(gFrameDim+1u)/2u;
    float2 coord=(float2(pixel)-float2(gLspFrame&1u,(gLspFrame>>1u)&1u))*.5f;
    int2 base=int2(floor(coord));float2 f=frac(coord);float4 value=0.f;float total=0.f;
    for(uint c=0;c<4;++c)
    {
        int2 q=clamp(base+int2(c&1u,c>>1u),int2(0),int2(halfDim)-1);
        LspProbe sample=lspLoadProbe(lspAOPixel(uint2(q)));
        float w=((c&1u)?f.x:1.f-f.x)*((c&2u)?f.y:1.f-f.y)*lspPlaneWeight(p,sample).x;
        value+=gLspShortAO[q]*w;total+=w;
    }
    value=total>1e-5f?value/total:float4(p.normal,1.f);
    value.xyz/=max(length(value.xyz),1e-5f);
    return value;
}
[numthreads(8,8,1)]
void lspAOUpsample(uint3 id:SV_DispatchThreadID)
{
    uint2 pixel=id.xy;if(any(pixel>=gFrameDim)) return;
    LspProbe p=lspLoadProbe(pixel);
    gLspAOFull[pixel]=p.valid?lspReadAO(pixel,p):float4(0.f,0.f,0.f,1.f);
}
float3 lspAOMultiBounce(float3 albedo,float ao)
{
    float3 a=2.0404f*albedo-.3324f,b=-4.7951f*albedo+.6417f,c=2.7552f*albedo+.6903f;
    return max(float3(ao),((ao*a+b)*ao+c)*ao);
}
[numthreads(64,1,1)]
void lspScatter(uint3 group:SV_GroupID,uint lane:SV_GroupIndex)
{
    uint i=group.x+group.y*gLspGrid.x; if(i>=lspCount()) return;
    [unroll] for(uint j=0;j<4;++j) lspAccum[lane][j]=0u;
    lspAccum[lane][4]=asuint(65504.f);
    uint movingResolution=16u>>((gLspRayInfo[i*64u+lane]>>12u)&15u);
    float movingWeight=64.f/float(movingResolution*movingResolution);
    lspSharedRGB[lane]=float3(float(gLspTraceMoving[i*64u+lane])*movingWeight,0.f,0.f);
    GroupMemoryBarrierWithGroupSync();
    LspProbe p=gLspProbes[i];
    if(p.valid)
    {
        uint info=gLspRayInfo[i*64u+lane], resolution=16u>>((info>>12u)&15u);
        uint2 tile=lspProbeTile(i,p);
        float2 xy=(float2(info&63u,(info>>6u)&63u)+lspNoise(tile,gLspFrame&7u))*8.f/float(resolution)-.5f;
        int2 q=int2(floor(xy))+int2(frac(xy)>=lspNoise(tile,(gLspFrame&7u)+32u)); q=lspWrap(q);
        uint dest=uint(q.x+q.y*8);
        float4 sample=gLspTraces[i*64u+lane];
        float3 lighting=sample.rgb*(64.f/float(resolution*resolution));
        float peak=max(lighting.x,max(lighting.y,lighting.z));
        if(peak>10.f) lighting*=10.f/peak; // Native MaxRayIntensity, before scatter.
        const float scale=(4294967295.f/64.f)/10.f;
        InterlockedAdd(lspAccum[dest][0],uint(lighting.r*scale));
        InterlockedAdd(lspAccum[dest][1],uint(lighting.g*scale));
        InterlockedAdd(lspAccum[dest][2],uint(lighting.b*scale));
        InterlockedOr(lspAccum[dest][3],1u);
        InterlockedMin(lspAccum[dest][4],asuint(min(sample.w,65504.f)));
    }
    GroupMemoryBarrierWithGroupSync();
    float3 radiance=float3(lspAccum[lane][0],lspAccum[lane][1],lspAccum[lane][2])*(10.f*64.f/4294967295.f);
    gLspRadianceOut[i*64u+lane]=float4(radiance,lspAccum[lane][3]>0u?asfloat(lspAccum[lane][4]):-1.f);
    for(uint step=32u;step>0u;step>>=1u)
    {
        if(lane<step) lspSharedRGB[lane]+=lspSharedRGB[lane+step];
        GroupMemoryBarrierWithGroupSync();
    }
    if(lane==0u) gLspMoving[i]=lspSharedRGB[0].x/64.f;
}
[numthreads(64,1,1)]
void lspSpatial(uint3 group:SV_GroupID,uint lane:SV_GroupIndex)
{
    uint i=group.x+group.y*gLspGrid.x; if(i>=lspCount()) return;
    LspProbe p=gLspProbes[i];
    float4 current=gLspRadiance[i*64u+lane];
    float3 sum=current.w>=0.f?current.rgb:float3(0.f); float total=current.w>=0.f?1.f:0.f;
    uint2 tile=lspProbeTile(i,p);
    float3 direction=lspDirection((float2(lane&7u,lane>>3u)+lspNoise(tile,gLspFrame&7u))/8.f);
    bool strongFilter=gLspMoving[i]>.01f;
    bool relaxAngle=gLspDisocclusion[i]!=0u || strongFilter;
    const int2 offsets[12]={int2(-1,0),int2(1,0),int2(0,-1),int2(0,1),int2(-2,0),int2(2,0),int2(0,-2),int2(0,2),int2(-1,1),int2(1,1),int2(-1,-1),int2(1,-1)};
    for(uint j=0;j<(strongFilter?12u:4u);++j)
    {
        int2 coord=int2(tile)+offsets[j];
        if(any(coord<0) || any(coord>=int2(gLspGrid))) continue;
        uint neighbor=lspIndex(uint2(coord)); LspProbe n=gLspProbes[neighbor];
        float4 value=gLspRadiance[neighbor*64u+lane];
        if(!n.valid || value.w<0.f) continue;
        float relative=(n.depth-p.depth)/max(p.depth,1e-5f);
        float positionWeight=exp2(-1000.f*relative*relative);
        float distance=current.w>=0.f?min(value.w,current.w):value.w;
        float3 toHit=n.position+direction*distance-p.position;
        float angle=acos(clamp(dot(toHit,direction)/max(length(toHit),1e-5f),-1.f,1.f));
        float weight=positionWeight*(relaxAngle?1.f:(1.f-saturate(angle/(M_PI/18.f))));
        sum+=value.rgb*weight; total+=weight;
    }
    gLspRadianceOut[i*64u+lane]=float4(total>0.f?sum/total:float3(0.f),current.w);
}
[numthreads(64,1,1)]
void lspSH(uint3 group:SV_GroupID,uint lane:SV_GroupIndex)
{
    uint i=group.x+group.y*gLspGrid.x; if(i>=lspCount()) return;
    float b[9]; lspBasis(lspDirection((float2(lane&7u,lane>>3u)+.5f)/8.f),b);
    lspSharedRGB[lane]=gLspRadiance[i*64u+lane].rgb;
    [unroll] for(uint j=0;j<9;++j) lspSharedSH[lane][j]=b[j];
    GroupMemoryBarrierWithGroupSync();
    if(lane<9u)
    {
        float3 sum=0.f;
        for(uint j=0;j<64;++j) sum+=lspSharedRGB[j]*lspSharedSH[j][lane];
        gLspSH[i*9u+lane]=float4(sum*(4.f*M_PI/64.f),0.f);
    }
}
float2 lspInverseDirection(float3 direction)
{
    float3 a=abs(direction);float r=sqrt(max(0.f,1.f-a.z));
    float phi=atan2(a.y,a.x)*(2.f/M_PI);
    float2 uv=float2(r-phi*r,phi*r);
    if(direction.z<0.f) uv=1.f-uv.yx;
    uv*=float2(direction.x<0.f?-1.f:1.f,direction.y<0.f?-1.f:1.f);
    return uv*.5f+.5f;
}
[numthreads(64,1,1)]
void lspIrradiance(uint3 group:SV_GroupID,uint lane:SV_GroupIndex)
{
    uint i=group.x+group.y*gLspGrid.x;if(i>=lspCount()) return;
    int2 q=int2(lane&7u,lane>>3u)-1;
    if(q.x<0) { q.x=-q.x-1;q.y=5-q.y; }
    else if(q.x>5) { q.x=11-q.x;q.y=5-q.y; }
    if(q.y<0) { q.y=-q.y-1;q.x=5-q.x; }
    else if(q.y>5) { q.y=11-q.y;q.x=5-q.x; }
    float basis[9];lspBasis(lspDirection((float2(q)+.5f)/6.f),basis);
    float3 value=0.f;
    [unroll] for(uint j=0;j<9;++j) value+=gLspSH[i*9u+j].rgb*(basis[j]*lspBand(j));
    uint2 pixel=lspCoord(i)*8u+uint2(lane&7u,lane>>3u);
    value=max(value,0.f);
    float3 error=value*float3(1.f/64.f,1.f/64.f,1.f/32.f);
    error=asfloat(asuint(error)&~0x007fffffu);
    gLspIrradianceOut[pixel]=value+error*(float(lspPCG(pixel).x)/65536.f);
}
float3 lspSampleIrradiance(uint i,float3 normal)
{
    float2 uv=lspInverseDirection(normal);
    float2 atlasSize=float2(gLspGrid.x*8u,((gLspCapacity+gLspGrid.x-1u)/gLspGrid.x)*8u);
    return gLspIrradiance.SampleLevel(gProbeSampler,(float2(lspCoord(i)*8u)+1.f+uv*6.f)/atlasSize,0.f);
}
[numthreads(8,8,1)]
void lspIntegrate(uint3 id:SV_DispatchThreadID)
{
    uint2 pixel=id.xy; if(any(pixel>=gFrameDim)) return;
    LspProbe p=lspLoadProbe(pixel);
    if(!p.valid) { gLspResolved[pixel]=0.f; return; }
    uint indices[4]; float4 weights,fallback;
    float2 noiseOffset=0.f;
    float jitterWidth=lerp(1.f,.5f,saturate((p.depth-5.f)/5.f)); // UE centimeters -> scene meters.
    float2 offset=(lspNoise(pixel,gLspFrame)*2.f-1.f)*16.f*jitterWidth;
    LspProbe jittered=lspLoadProbe(uint2(clamp(float2(pixel)+offset,0.f,float2(gFrameDim)-1.f)));
    float relative=dot(jittered.position-p.position,p.normal)/max(p.depth,1e-5f);
    if(gLspReconstructionJitter && jittered.valid && exp2(-1000000.f*relative*relative)>.01f) noiseOffset=offset;
    lspWeights(p,true,indices,weights,fallback,noiseOffset);
    float total=dot(weights,float4(1.f)); bool valid=total>=.01f;
    if(!valid) { weights=fallback; total=dot(weights,float4(1.f)); valid=total>=.01f; }
    if(!valid) InterlockedAdd(gLspCounters[2],1u);
    float3 irradiance=0.f; float moving=0.f;
    if(valid)
    {
        weights/=total;
        // Native default: stochastic single-probe interpolation. The geometry
        // jitter and scalar sample are decorrelated using the blue-noise period.
        if(gLspStochasticInterpolation)
        {
            float random=min(lspNoise(pixel,gLspFrame+32u).x,.99f);
            uint chosen=random>=weights.x+weights.y+weights.z?3u:random>=weights.x+weights.y?2u:random>=weights.x?1u:0u;
            irradiance=lspSampleIrradiance(indices[chosen],p.normal);
            moving=gLspMoving[indices[chosen]];
        }
        else
        {
            [unroll] for(uint c=0;c<4;++c)
            {
                if(weights[c]<=0.f) continue;
                irradiance+=lspSampleIrradiance(indices[c],p.normal)*weights[c];
                moving+=gLspMoving[indices[c]]*weights[c];
            }
        }
    }
    gLspResolved[pixel]=float4(max(irradiance/M_PI,0.f),(valid?1.f:-1.f)*max(moving,.001f));
}
[numthreads(8,8,1)]
void lspTemporal(uint3 id:SV_DispatchThreadID)
{
    uint2 pixel=id.xy; if(any(pixel>=gFrameDim)) return;
    LspProbe p=lspLoadProbe(pixel);
    float4 current=gLspResolved[pixel];
    float3 result=current.rgb; float frames=0.f;
    float4 ao=0.f;
    if(gLspAOEnabled) ao=gLspAOFull[pixel];
    float2 uv=lspPreviousUV(p);
    if(p.valid && gLspScreenHistoryValid && all(uv>=0.f) && all(uv<1.f))
    {
        float2 coord=uv*float2(gFrameDim)-.5f, f=frac(coord); int2 base=int2(floor(coord));
        float3 history=0.f; float historyFrames=0.f, historyFast=0.f, weight=0.f; float4 historyAO=0.f;
        for(uint c=0;c<4;++c)
        {
            int2 q=base+int2(c&1u,c>>1u);
            if(any(q<0) || any(q>=int2(gFrameDim))) continue;
            float4 geometry=gLspGeometryHistory[q];
            // Native relative position test, with visibility-masked bilinear taps.
            if(!lspHistoryTapValid(p,geometry)) continue;
            float w=((c&1u)?f.x:1.f-f.x)*((c&2u)?f.y:1.f-f.y);
            float4 h=gLspLightingHistory[q];
            history+=h.rgb*w; historyFrames+=h.w*w; weight+=w;
            historyFast+=max(0.f,geometry.w-1.f)*w;
            if(gLspAOEnabled) historyAO+=gLspAOHistory[q]*w;
        }
        if(weight>1e-5f)
        {
            history/=weight; frames=min(historyFrames/weight+1.f,gLspTemporalMaxFrames);
            float fast=saturate(min((saturate(abs(current.w)*10.f)-.2f)/.8f,.9f));
            // Preserve the previous fast-update amount to speed recovery around moving surfaces.
            float previousFast=min(historyFast/weight,.9f);
            frames=min(frames,(1.f-max(fast,previousFast))*gLspTemporalMaxFrames);
            float alpha=1.f/(1.f+frames);
            if(current.w<0.f && frames>=1.f) alpha=1.f/(1.f+4.f*frames);
            result=lerp(history,result,alpha);
            if(gLspAOEnabled)
            {
                // Default AO neighborhood clamp (scale 1), followed by temporal lerp.
                float4 mean=0.f,second=0.f;float samples=0.f;
                for(int y=-1;y<=1;++y) for(int x=-1;x<=1;++x)
                {
                    uint2 q=uint2(clamp(int2(pixel)+int2(x,y),int2(0),int2(gFrameDim)-1));
                    if(!HitInfo(gVBuffer[q]).isValid()) continue;
                    float4 sample=gLspAOFull[q];mean+=sample;second+=sample*sample;samples+=1.f;
            }
            mean/=max(samples,1.f);float4 extent=sqrt(max(second/max(samples,1.f)-mean*mean,0.f));
            ao=lerp(clamp(historyAO/weight,mean-extent,mean+extent),ao,alpha);
            }
        }
    }
    float newFast=saturate(min((saturate(abs(current.w)*10.f)-.2f)/.8f,.9f));
    gLspGeometryOut[pixel]=float4(p.position,p.valid?1.f+newFast:0.f);
    gLspLightingOut[pixel]=float4(result,frames);
    if(gLspAOEnabled)
    {
        ao.xyz/=max(length(ao.xyz),1e-5f);
        gLspAOOut[pixel]=ao;
    }
    float3 indirect=0.f;
    if(p.valid)
    {
        ShadingData sd=loadTriangleSurface(HitInfo(gVBuffer[pixel]),primaryRayDirection(pixel));
        let material=gScene.materials.getMaterialInstance(sd,ExplicitLodTextureSampler(0.f),primaryMaterialHints());
        float3 albedo=material.getProperties(sd).diffuseReflectionAlbedo;
        float3 aoFactor=1.f;
        if(gLspAOEnabled) aoFactor=lspAOMultiBounce(min(albedo,.5f),saturate(ao.w));
        indirect=result*aoFactor*albedo*gIntensity;
    }
    indirect=finiteRadiance(indirect,3u);
    gOutputColor[pixel]=float4(gOutputColor[pixel].rgb+indirect,1.f);
#if OUTPUT_INDIRECT
    gOutputIndirect[pixel]=float4(indirect,1.f);
#endif
#if OUTPUT_GATHER_DIFFUSE
    gOutputGatherDiffuse[pixel]=float4(indirect,1.f);
#endif
}
#endif
