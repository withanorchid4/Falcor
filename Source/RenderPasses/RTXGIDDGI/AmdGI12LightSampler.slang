/*
Copyright (c) 2025 Advanced Micro Devices, Inc. All rights reserved.
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:
The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.
THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
Adapted from Capsaicin v1.3 914b91596cd119eda85fbc1d3c7ee6ac391b1452:
light_sampler_grid_stream{,_bounds.comp,_build.comp}, reservoir.hlsl.
*/
#ifndef AMD_GI12_LIGHT_SAMPLER_SLANG
#define AMD_GI12_LIGHT_SAMPLER_SLANG
#include "AmdGI12Scene.slang"
import Rendering.Lights.LightHelpers;

// World-space ReSTIR is NOT the basic per-vertex RIS reservoir below.
#if defined(USE_RESAMPLING) && USE_RESAMPLING
#error World-space ReSTIR temporal/spatial reuse is not ported; USE_RESAMPLING must be false.
#endif
#if defined(LIGHTSAMPLERSTREAM_RES_MANYLIGHTS) || defined(LIGHTSAMPLERSTREAM_RES_USE_RESAMPLE) || defined(LIGHTSAMPLERSTREAM_RES_RANDOM_MERGE) || defined(LIGHTSAMPLERSTREAM_USE_OCTAHEDRON_SAMPLING)
#error This port implements the native default grid stream variant only.
#endif
// Native RenderOptions merge_type=1, resample=false, octahedron=false,
// parallel_build=false, centroid_build=false, cell_overlap=false.
#ifndef LIGHTSAMPLERSTREAM_RES_FAST_MERGE
#define LIGHTSAMPLERSTREAM_RES_FAST_MERGE
#endif
struct LightSamplingConstants { uint maxCellsPerAxis; uint maxNumLightsPerCell; };
struct LightSamplingConfiguration
{
    uint4 numCells; float3 cellSize; float pad;
    float3 sceneMin; float pad2; float3 sceneExtent; float pad3;
};
ConstantBuffer<LightSamplingConstants> g_LightSampler_Constants;
RWStructuredBuffer<LightSamplingConfiguration> g_LightSampler_Configuration;
RWStructuredBuffer<uint> g_LightSampler_CellsIndex;
RWStructuredBuffer<float2> g_LightSampler_CellsReservoirs;
RWStructuredBuffer<uint> g_LightSampler_BoundsLength;
RWStructuredBuffer<float3> g_LightSampler_MinBounds;
RWStructuredBuffer<float3> g_LightSampler_MaxBounds;
// Must reflect actual scene env-map presence; no synthetic sky is substituted.
uint getNumberLights()
{
    return gScene.getLightCount() + (g_AmdGI12UseEmissiveLights != 0 ? gScene.lightCollection.getActiveTriangleCount() : 0) + g_AmdGI12HasEnvironment;
}
struct GI12LightSample { float3 radiance; float3 direction; float distance; };
float gi12Luminance(float3 v) { return dot(v, float3(0.2126f, 0.7152f, 0.0722f)); }
float3 gi12Environment(float3 direction)
{
    return g_AmdGI12HasEnvironment != 0 ? gScene.envMap.eval(direction) : float3(0);
}
// radiance is incident radiance divided by the conditional light-surface PDF,
// exactly like Falcor AnalyticLightSample.Li. Selection PDF is handled by RIS.
GI12LightSample gi12EvaluateLight(uint index, float3 world, float2 u)
{
    GI12LightSample result = {};
    result.distance = 1e30f;
    const uint analyticCount = gScene.getLightCount();
    if (index < analyticCount)
    {
        LightData light = gScene.getLight(index);
        AnalyticLightSample ls = {};
        bool valid = false;
        switch (LightType(light.type))
        {
        case LightType::Point: valid = samplePointLight(world, light, ls); break;
        case LightType::Directional: valid = sampleDirectionalLight(world, light, ls); break;
        case LightType::Distant: valid = sampleDistantLight(world, light, u, ls); break;
        case LightType::Rect: valid = sampleRectAreaLight(world, light, u, ls); break;
        case LightType::Disc: valid = sampleDiscAreaLight(world, light, u, ls); break;
        case LightType::Sphere: valid = sampleSphereAreaLight(world, light, u, ls); break;
        }
        if (valid) { result.radiance = ls.Li; result.direction = ls.dir; result.distance = min(ls.distance, 1e30f); }
        return result;
    }
    index -= analyticCount;
    uint emissiveCount = g_AmdGI12UseEmissiveLights != 0 ? gScene.lightCollection.getActiveTriangleCount() : 0;
    if (index < emissiveCount)
    {
        uint triangleIndex = gScene.lightCollection.activeTriangles[index];
        EmissiveTriangle tri = gScene.lightCollection.getTriangle(triangleIndex);
        float2 uv = u.x + u.y <= 1.f ? u : 1.f - u;
        float3 bary = float3(1.f - uv.x - uv.y, uv);
        float3 lightPoint = tri.posW[0] * bary.x + tri.posW[1] * bary.y + tri.posW[2] * bary.z;
        float3 crossN = cross(tri.posW[1] - tri.posW[0], tri.posW[2] - tri.posW[0]);
        float normalLength = length(crossN);
        float3 delta = lightPoint - world;
        float distanceSquared = max(dot(delta, delta), 1e-9f);
        result.distance = sqrt(distanceSquared);
        result.direction = delta / result.distance;
        float cosTheta = normalLength > 0 ? saturate(dot(crossN / normalLength, -result.direction)) : 0;
        result.radiance = gScene.materials.evalEmissive(tri.materialID, tri.getTexCoord(bary)) * (0.5f * normalLength * cosTheta / distanceSquared);
    }
    else if (g_AmdGI12HasEnvironment != 0 && index == emissiveCount)
    {
        float z = 1.f - 2.f * u.x;
        float phi = 6.28318530718f * u.y;
        result.direction = float3(sqrt(max(0.f, 1.f - z*z)) * cos(phi), z, sqrt(max(0.f, 1.f-z*z)) * sin(phi));
        result.radiance = gi12Environment(result.direction) * 12.56637061436f;
    }
    return result;
}
// Native eight-corner cell-volume distribution. Falcor has no Capsaicin point
// light finite-range attenuation; use the actual Falcor light evaluation.
float gi12LightVolumeWeight(uint index, float3 minBB, float3 extent)
{
    uint analyticCount = gScene.getLightCount();
    uint emissiveCount = g_AmdGI12UseEmissiveLights != 0 ? gScene.lightCollection.getActiveTriangleCount() : 0;
    if(index >= analyticCount && index < analyticCount + emissiveCount)
    {
        uint triIndex=gScene.lightCollection.activeTriangles[index-analyticCount];
        EmissiveTriangle tri=gScene.lightCollection.getTriangle(triIndex);
        float3 centre=(tri.posW[0]+tri.posW[1]+tri.posW[2])/3.f;
        float3 crossN=cross(tri.posW[1]-tri.posW[0],tri.posW[2]-tri.posW[0]);
        float normalLength=length(crossN);
        if(normalLength<=0) return 0;
        float sumGeometry=0;
        for(uint c=0;c<8;++c)
        {
            float3 delta=minBB+extent*float3(c&1?1:0,c&2?1:0,c&4?1:0)-centre;
            float d2=max(dot(delta,delta),1e-9f);
            sumGeometry+=abs(dot(crossN/normalLength,delta*rsqrt(d2)))/d2;
        }
        return gi12Luminance(gScene.lightCollection.getAverageRadiance(triIndex)) * (0.5f*normalLength*0.125f*sumGeometry);
    }
    if(index<analyticCount)
    {
        LightData light=gScene.getLight(index);
        if(LightType(light.type)==LightType::Directional || LightType(light.type)==LightType::Distant)
            return gi12Luminance(light.intensity);
        if(LightType(light.type)==LightType::Point)
        {
            // Native point/spot proposal uses conservative cone-sphere overlap,
            // not spotlight attenuation at eight corners (a cone may cross the
            // cell interior while missing every corner). Falcor has no range.
            float3 centre=minBB+0.5f*extent;
            float radius=length(0.5f*extent);
            float3 delta=centre-light.posW;
            float d=length(delta);
            if(light.openingAngle<1.57079632679f && d>radius)
            {
                float axisAngle=acos(clamp(dot(delta/d,light.dirW),-1.f,1.f));
                if(axisAngle>light.openingAngle+asin(saturate(radius/d))) return 0;
            }
            float sum=0;
            for(uint c=0;c<8;++c)
            {
                float3 deltaCorner=minBB+extent*float3(c&1?1:0,c&2?1:0,c&4?1:0)-light.posW;
                sum+=1.f/(0.0001f+dot(deltaCorner,deltaCorner));
            }
            return gi12Luminance(light.intensity)*(0.125f*sum);
        }
        // Analytic area emitter support cannot be inferred from one random
        // surface point (sphere's fixed point can face away from the whole box).
        // Use native area/abs-cos eight-corner proxy, with centre distance and
        // projected-normal bound for the genuinely curved sphere geometry.
        float3 normal=normalize(mul(light.transMatIT,float4(0,0,1,0)).xyz);
        float sum=0;
        for(uint c=0;c<8;++c)
        {
            float3 delta=minBB+extent*float3(c&1?1:0,c&2?1:0,c&4?1:0)-light.posW;
            float d2=max(dot(delta,delta),1e-9f);
            float cosine=LightType(light.type)==LightType::Sphere?1.f:abs(dot(normal,delta*rsqrt(d2)));
            sum+=cosine/d2;
        }
        return gi12Luminance(light.intensity)*light.surfaceArea*(0.125f*sum);
    }
    if (g_AmdGI12HasEnvironment != 0 && index == getNumberLights()-1)
    {
        // Native cube-map last mip averages each face. Falcor is lat-long:
        // sample its coarsest available mip, not six full-resolution texels.
        uint width,height,levels; gScene.envMap.envMap.GetDimensions(0,width,height,levels);
        return gi12Luminance(gScene.envMap.eval(float2(0.5f),float(max(levels,1u)-1u))) * 12.56637061436f;
    }
    return 0;
}
namespace LightSamplerGrid
{
    uint getCellIndex(uint3 cell)
    {
        uint4 n = g_LightSampler_Configuration[0].numCells;
        return (cell.x + n.x * (cell.y + n.y * cell.z)) * n.w;
    }
    uint3 getCellFromPosition(float3 position)
    {
        LightSamplingConfiguration c = g_LightSampler_Configuration[0];
        return uint3(clamp(floor((position-c.sceneMin)/c.sceneExtent * float3(c.numCells.xyz)), 0.f, float3(c.numCells.xyz)-1.f));
    }
    float3 getCellJitteredBB(uint3 cell, out float3 extent)
    {
        LightSamplingConfiguration c = g_LightSampler_Configuration[0];
        extent = c.cellSize * 2.f;
        return (float3(cell)-0.5f) * c.cellSize + c.sceneMin;
    }
    uint getCellIndexFromJitteredPosition(float3 world, inout SampleGenerator sg)
    {
        world += (2.f * float3(sampleNext1D(sg), sampleNext1D(sg), sampleNext1D(sg))-1.f) * 0.5f * g_LightSampler_Configuration[0].cellSize;
        return getCellIndex(getCellFromPosition(world));
    }
}
void requestLightSampleLocation(float3 position)
{
    float3 lo = WaveActiveMin(position), hi = WaveActiveMax(position);
    if (WaveIsFirstLane())
    {
        uint offset; InterlockedAdd(g_LightSampler_BoundsLength[0], 1, offset);
        uint capacity, stride; g_LightSampler_MinBounds.GetDimensions(capacity,stride);
        if(offset<capacity)
        {
            g_LightSampler_MinBounds[offset] = lo;
            g_LightSampler_MaxBounds[offset] = hi;
        }
    }
}
RWStructuredBuffer<float3> g_LightSampler_PartialMinBounds;
RWStructuredBuffer<float3> g_LightSampler_PartialMaxBounds;
groupshared float3 gi12BoundsMin[256];
groupshared float3 gi12BoundsMax[256];
void gi12ReduceBoundsGroup(uint lane,float3 lo,float3 hi)
{
    gi12BoundsMin[lane]=lo; gi12BoundsMax[lane]=hi;
    GroupMemoryBarrierWithGroupSync();
    for(uint offset=128;offset>0;offset>>=1)
    {
        if(lane<offset)
        {
            gi12BoundsMin[lane]=min(gi12BoundsMin[lane],gi12BoundsMin[lane+offset]);
            gi12BoundsMax[lane]=max(gi12BoundsMax[lane],gi12BoundsMax[lane+offset]);
        }
        GroupMemoryBarrierWithGroupSync();
    }
}
// Pass1: ceil(boundsCapacity/256) groups; Pass2 one group. UAV barrier
// between passes is mandatory, as is FinalizeBounds -> CalculateBounds.
[numthreads(256,1,1)]
void ReduceBounds(uint did:SV_DispatchThreadID,uint lane:SV_GroupIndex,uint group:SV_GroupID)
{
    uint capacity,stride; g_LightSampler_MinBounds.GetDimensions(capacity,stride);
    uint count=min(g_LightSampler_BoundsLength[0],capacity);
    float3 lo=float3(3.402823466e38f),hi=-lo;
    if(did<count) { lo=g_LightSampler_MinBounds[did];hi=g_LightSampler_MaxBounds[did]; }
    gi12ReduceBoundsGroup(lane,lo,hi);
    if(lane==0) { g_LightSampler_PartialMinBounds[group]=gi12BoundsMin[0];g_LightSampler_PartialMaxBounds[group]=gi12BoundsMax[0]; }
}
[numthreads(256,1,1)]
void FinalizeBounds(uint lane:SV_GroupIndex)
{
    uint capacity,stride;g_LightSampler_MinBounds.GetDimensions(capacity,stride);
    uint count=min(g_LightSampler_BoundsLength[0],capacity);
    uint partialCount=(count+255)/256;
    float3 lo=float3(3.402823466e38f),hi=-lo;
    for(uint i=lane;i<partialCount;i+=256)
    {
        lo=min(lo,g_LightSampler_PartialMinBounds[i]);hi=max(hi,g_LightSampler_PartialMaxBounds[i]);
    }
    gi12ReduceBoundsGroup(lane,lo,hi);
    if(lane==0 && count>0) { g_LightSampler_MinBounds[0]=gi12BoundsMin[0];g_LightSampler_MaxBounds[0]=gi12BoundsMax[0]; }
}
[numthreads(1,1,1)]
void CalculateBounds()
{
    float3 lo = g_LightSampler_MinBounds[0], hi = g_LightSampler_MaxBounds[0];
    // Guard flat/empty bounds, unlike native divide-by-zero for degenerate AABB.
    float3 extent = max(hi-lo, float3(1e-5f));
    float cellScale = max(max(extent.x, extent.y), extent.z) / max(g_LightSampler_Constants.maxCellsPerAxis, 1u);
    uint3 n = uint3(max(ceil(extent/cellScale), 1.f));
    uint reservoirs = min(g_LightSampler_Constants.maxNumLightsPerCell, getNumberLights());
    LightSamplingConfiguration c = {};
    c.numCells = uint4(n, reservoirs); c.cellSize = extent/float3(n); c.sceneMin = lo; c.sceneExtent = extent;
    g_LightSampler_Configuration[0] = c;
    g_DispatchCommandBuffer[0].num_groups_x = (n.x * reservoirs + 127)/128;
    g_DispatchCommandBuffer[0].num_groups_y = n.y;
    g_DispatchCommandBuffer[0].num_groups_z = n.z;
}
[numthreads(128,1,1)]
void Build(uint3 did : SV_DispatchThreadID)
{
    uint reservoirsPerCell = g_LightSampler_Configuration[0].numCells.w;
    if (reservoirsPerCell == 0) return;
    uint3 cell = uint3(did.x/reservoirsPerCell, did.yz);
    if (any(cell >= g_LightSampler_Configuration[0].numCells.xyz)) return;
    uint reservoirID = did.x % reservoirsPerCell;
    uint cellIndex = LightSamplerGrid::getCellIndex(cell) + reservoirID;
    SampleGenerator sg = SampleGenerator(uint2(cellIndex,0), g_FrameIndex);
    float3 extent; float3 lo = LightSamplerGrid::getCellJitteredBB(cell, extent);
    uint storedLight = 0xffffffffu; float storedWeight = 0, totalWeight = 0;
    float j = sampleNext1D(sg), pNone = 1;
    // Native strided partition, NOT uniform direct-light selection.
    for (uint lightIndex = reservoirID; lightIndex < getNumberLights(); lightIndex += reservoirsPerCell)
    {
        float weight = gi12LightVolumeWeight(lightIndex, lo, extent);
        if (weight > 0)
        {
            totalWeight += weight;
            float p = weight/totalWeight; j -= p*pNone; pNone *= 1-p;
            if (j <= 0) { storedLight = lightIndex; storedWeight = weight; j = sampleNext1D(sg); pNone = 1; }
        }
    }
    g_LightSampler_CellsIndex[cellIndex] = storedLight;
    g_LightSampler_CellsReservoirs[cellIndex] = float2(storedWeight,totalWeight);
}
uint gi12SampleCellRange(inout SampleGenerator sg, uint cell, uint count, out float lightPDF)
{
    lightPDF = 0;
    if (count == 0) return 0xffffffffu;
    uint selected = 0xffffffffu; float selectedTarget = 0, totalWeight = 0;
    float j = sampleNext1D(sg), pNone = 1;
    for (uint i=cell; i<cell+count; ++i)
    {
        float2 weights = g_LightSampler_CellsReservoirs[i];
        if (weights.y > 0)
        {
            totalWeight += weights.y;
            float p=weights.y/totalWeight; j-=p*pNone; pNone*=1-p;
            if (j<=0) { selected=g_LightSampler_CellsIndex[i]; selectedTarget=weights.x; j=sampleNext1D(sg); pNone=1; }
        }
    }
    lightPDF = totalWeight > 0 ? selectedTarget/totalWeight : 0;
    return selected;
}
uint sampleLights(inout SampleGenerator sg,float3 world,float3 normal,out float lightPDF)
{
    uint cell=LightSamplerGrid::getCellIndexFromJitteredPosition(world,sg);
    return gi12SampleCellRange(sg,cell,min(g_LightSampler_Configuration[0].numCells.w,getNumberLights()),lightPDF);
}
struct LightSample { uint index; float2 sampleParams; };
struct Reservoir
{
    LightSample lightSample; float M; float W; float visibility;
    bool isValid() { return M > 0 && W > 0 && isfinite(W); }
};
bool gi12ValidDiffuseReflection(ShadingData sd,BSDFProperties properties,float3 direction)
{
    bool validTangent;
    ShadingFrame sf=ShadingFrame::createSafe(properties.guideNormal,sd.tangentW,validTangent);
    return dot(direction,sd.getOrientedFaceNormal())>0.f &&
        isValidHemisphereReflection(sd,sf,sf.toLocal(sd.V),sf.toLocal(direction),direction);
}
Reservoir sampleLightsListCone(inout SampleGenerator sg,ShadingData sd,BSDFProperties properties)
{
    Reservoir r = {}; r.visibility = 1;
    float selectedTarget = 0;
    uint cell=LightSamplerGrid::getCellIndexFromJitteredPosition(sd.posW,sg);
    uint numLights=min(g_LightSampler_Configuration[0].numCells.w,getNumberLights());
    uint newLights=min(numLights,8u);
    if(newLights==0) return r;
    // Native merge_type1: one sample per disjoint segment, without replacement.
    uint lightsPerSegment=(numLights+7u)/8u;
    uint indices[8];float pdfs[8];uint lightsAdded=0;
    uint start=cell;
    for(uint i=0;i<newLights && start<cell+numLights;++i)
    {
        uint end=min(start+lightsPerSegment,cell+numLights);
        float pdf;uint index=gi12SampleCellRange(sg,start,end-start,pdf);
        start=end;
        if(index==0xffffffffu || pdf<=0) continue;
        indices[lightsAdded]=index;pdfs[lightsAdded]=pdf;++lightsAdded;
    }
    for(uint i=0;i<lightsAdded;++i)
    {
        uint index=indices[i];
        float pdf=pdfs[i]/float(lightsAdded);
        float2 uv=sampleNext2D(sg);
        GI12LightSample ls=gi12EvaluateLight(index,sd.posW,uv);
        float3 albedo=properties.diffuseReflectionAlbedo;
        float3 normalizedAlbedo=gi12Luminance(albedo)>0?albedo/gi12Luminance(albedo):float3(1);
        float f=gi12ValidDiffuseReflection(sd,properties,ls.direction)?gi12Luminance(normalizedAlbedo*(saturate(dot(properties.guideNormal,ls.direction))/3.14159265359f)*ls.radiance):0.f;
        float weight1=r.M/(r.M+1)*selectedTarget*r.W;
        float weight2=f/((r.M+1)*max(pdf,1e-30f));
        float sum=weight1+weight2;
        if(sampleNext1D(sg)*sum<weight2) {r.lightSample.index=index;r.lightSample.sampleParams=uv;selectedTarget=f;}
        r.W=sum/max(selectedTarget,1e-30f);r.M+=1;
    }
    return r;
}
uint4 packReservoir(Reservoir r)
{
    return uint4(r.lightSample.index, f32tof16(r.lightSample.sampleParams.x) | (f32tof16(r.lightSample.sampleParams.y)<<16), asuint(r.W), f32tof16(r.M) | (f32tof16(r.visibility)<<16));
}
Reservoir unpackReservoir(uint4 p)
{
    Reservoir r; r.lightSample.index=p.x; r.lightSample.sampleParams=float2(f16tof32(p.y&65535),f16tof32(p.y>>16));
    r.W=asfloat(p.z); r.M=f16tof32(p.w&65535); r.visibility=f16tof32(p.w>>16); return r;
}
float4 Reservoir_PackIndirectSample(float3 origin,float3 world)
{
    return asfloat(uint4(f32tof16(origin.x)|(f32tof16(origin.y)<<16),f32tof16(origin.z),f32tof16(world.x)|(f32tof16(world.y)<<16),f32tof16(world.z)));
}
void Reservoir_UnpackIndirectSample(float4 p,out float3 origin,out float3 world)
{
    uint4 u=asuint(p); origin=float3(f16tof32(u.x&65535),f16tof32(u.x>>16),f16tof32(u.y&65535));
    world=float3(f16tof32(u.z&65535),f16tof32(u.z>>16),f16tof32(u.w&65535));
}
RWStructuredBuffer<float4> g_Reservoir_IndirectSampleBuffer;
// Native material buffer remains uint2; Lambert albedo uses its first RGB halfs.
RWStructuredBuffer<uint2> g_Reservoir_IndirectSampleMaterialBuffer;
RWStructuredBuffer<uint4> g_Reservoir_IndirectSampleReservoirBuffer;
uint2 gi12PackAlbedo(float3 a) { return uint2(f32tof16(a.x)|(f32tof16(a.y)<<16), f32tof16(a.z)); }
float3 gi12UnpackAlbedo(uint2 p) { return float3(f16tof32(p.x&65535),f16tof32(p.x>>16),f16tof32(p.y&65535)); }
#endif
