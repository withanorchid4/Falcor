// Derived from Tomasz Stachowiak's kajiya RTDGI, commit
// 9fdec0f074f9f822d395f9cfd041b58749e32303, assets/shaders/rtdgi/* and inc/reservoir.hlsl.
// Copyright (c) 2019 Embark Studios. MIT license (external/kajiya/LICENSE-MIT).
// Permission is hereby granted, free of charge, to any person obtaining a copy
// of this software and associated documentation files (the "Software"), to deal
// in the Software without restriction, including without limitation the rights
// to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
// of the Software, and to permit persons to whom the Software is furnished to do
// so, subject to the following conditions:
// The above copyright notice and this permission notice shall be included in all
// copies or substantial portions of the Software.
// THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
// IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
// FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
// AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
// LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
// OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
// SOFTWARE.
// Falcor adaptations: scene/material/AS bridge and unexposed physical radiance.
// Native image SoA, packed payload indirection and compute topology are restored.
// This remains an in-progress port; see the explicit outstanding parity checklist.
// See docs/KajiyaRTDGI.md for the precise fidelity boundary and unsupported inputs.
#if KAJIYA_RTDGI
#if OUTPUT_RESTIR_DEBUG
RWTexture2D<float4> gRestirDebug;
#endif
#if RESTIR_MOTION && !RESTIR_GATHER
Texture2D<float2> gMotionVectors;
#endif
cbuffer KajiyaRTDGICB
{
    uint2 gKrtDim;
    uint2 gKrtHalfDim;
    uint gKrtFrame;
    uint gKrtPass;
    bool gKrtValid;
    bool gKrtAOEnabled;
    bool gKrtLumenAO;
    bool gKrtTemporalPermutations;
    float4x4 gKrtViewProj;
    float4x4 gKrtPreviousViewProj;
    float4x4 gKrtPreviousView;
}
uint lspAOFrame() { return gKrtFrame; }
#include "LumenShortRangeAO.slang"
Texture2D<float2> gKrtLumenAOHistory;
RWTexture2D<float2> gKrtLumenAOOut;
// Register-local view only. Persistent state lives exclusively in native typed
// images. Surface is the stream receiver, not the selected ray's source.
struct KrtSample
{
    float4 hit;          // world endpoint; w finite hit (sky endpoint at 1e4)
    float4 radiance;     // outgoing B radiance, w unused
    float4 originM;      // selected ray's original trace origin; w effective stream M
    float4 normalW;      // B normal; w reservoir W (original proposal normalization = 1)
    float4 surface;      // receiver world position; w positive camera-view depth
    float4 primary;      // receiver normal; w valid
    float4 meta;         // x invalidity, y candidate distance sqrt running average, zw unused
    float4 spare;
};
// Persistent native images; KrtSample is only a transient register view.
RWTexture2D<float4> gKrtRadianceHistory, gKrtRadianceOut, gKrtOriginOut, gKrtRayOut;
Texture2D<float4> gKrtOriginHistory, gKrtRayHistory, gKrtCandidateMetaHistory, gKrtHitNormalHistory;
RWTexture2D<float4> gKrtCandidateMetaOut, gKrtHitNormalOut;
RWTexture2D<uint2> gKrtReservoirHistory, gKrtReservoirOut, gKrtReservoirSpatialOut;
Texture2D<uint2> gKrtReservoirInput, gKrtReservoirResolved;
RWTexture2D<float4> gKrtCandidateRadiance, gKrtCandidateNormal, gKrtCandidateHit;
RWTexture2D<uint4> gKrtPackedTemporal;
RWTexture2D<float> gKrtValidationPre, gKrtValidationCurrent, gKrtHalfSSAO;
Texture2D<float4> gKrtFeedback;
Texture2D<float2> gKrtMoments, gKrtInvalidityHistory;
RWTexture2D<float4> gKrtFeedbackOut;
RWTexture2D<float2> gKrtMomentsOut, gKrtInvalidityOut;
RWTexture2D<float4> gKrtReprojected, gKrtResolved, gKrtFiltered, gKrtSpatialFiltered;
RWTexture2D<float> gKrtAORaw, gKrtAOFiltered, gKrtAOFull, gKrtAOFinal, gKrtAOHistoryOut;
Texture2D<float> gKrtAOHistory;
RWTexture2D<float4> gKrtReprojection;
RWTexture2D<float> gKrtDepth, gKrtHalfDepth;
Texture2D<float> gKrtPreviousDepth;
RWTexture2D<float4> gKrtPackedNormal;
RWTexture2D<float4> gKrtHalfNormal, gKrtGeometricNormal, gKrtVelocity;
#if KAJIYA_RTDGI_OCCLUSION
Texture2D<float> gKrtOcclusion;
#endif
float krtOcclusion(uint2 p)
{
    if (!gKrtAOEnabled) return 1.f; // Also bypass an external occlusion override.
#if KAJIYA_RTDGI_OCCLUSION
    return saturate(gKrtOcclusion[p]);
#else
    return saturate(gKrtAOFinal[p].x);
#endif
}
uint krtIndex(uint2 p) { return p.y * gKrtHalfDim.x + p.x; }
uint2 krtPhase()
{
    const uint2 phases[4]={uint2(1,1),uint2(1,0),uint2(0,0),uint2(0,1)};
    return phases[gKrtFrame&3u];
}
uint2 krtPixel(uint2 p) { return min(p * 2u + krtPhase(), gKrtDim - 1u); }
bool krtInside(int2 p, uint2 dim) { return all(p >= 0) && all(p < int2(dim)); }
float krtLum(float3 v) { return max(0.f, dot(v, float3(.2126f,.7152f,.0722f))); }
float krtDepth(float3 p) { return max(1e-5f, -mul(gScene.camera.data.viewMat, float4(p,1.f)).z); }
float2 krtUV(float3 p, float4x4 matrix)
{
    float4 c = mul(matrix, float4(p,1.f));
    return c.w > 0.f ? c.xy / c.w * float2(.5f,-.5f) + .5f : float2(-1.f);
}
bool krtSurface(uint2 p, out ShadingData sd)
{
    HitInfo h = HitInfo(gVBuffer[p]);
    sd = {};
    if (!h.isValid()) return false;
    sd = loadTriangleSurface(h, primaryRayDirection(p));
    return validSurface(sd);
}
// Material construction, not the raw vertex frame, applies normal maps,
// double-sided orientation and the same primary normal-adjustment hint as shading.
float3 krtNormal(ShadingData sd)
{
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f), primaryMaterialHints());
    return material.getProperties(sd).guideNormal;
}
float3 krtCandidateOrigin(uint2 p,float3 surface,float3 normal);
float3 krtWorldNormal(float3 n) { return mul(transpose((float3x3)gScene.camera.data.viewMat),n); }
float3 krtPrimaryNormal(uint2 p) { return krtUnpackNormal(asuint(gKrtPackedNormal[p].y)); }
#include "KajiyaRTDGINativePacking.slang"
#include "KajiyaRTDGINativeSampling.slang"
float3 krtDirection(KrtSample r, float3 origin) { return normalize(r.hit.xyz-origin); }
float krtTarget(KrtSample r, float3 p, float3 n, bool cosine)
{
    float d = dot(krtDirection(r,p), n);
    return krtLum(r.radiance.xyz) * (cosine ? max(0.f,d) : (d >= 0.f ? 1.f : 0.f));
}
// Original Reservoir1spp update_with_stream / finish_stream. The transient view
// retains its uint source coordinates and writes only native packed reservoir state.
bool krtMerge(inout KrtSample selected, KrtSample r, float p, float weight, float noise,
    inout float sum, inout float count, inout float selectedP)
{
    count += r.originM.w;
    float w = p * weight * r.normalW.w * r.originM.w;
    if (!isfinite(w) || w < 0.f) return false;
    sum += w;
    if (w / sum >= noise)
    { selected = r; selectedP = p; return true; }
    return false;
}
void krtFinish(inout KrtSample r, float sum, float count, float selectedP)
{
    r.originM.w = count;
    r.normalW.w = min(10.f, max(0.f, sum / max(1e-8f,count*selectedP)));
}
float krtJacobian(KrtSample r, float3 destination, bool spatial)
{
    float3 a = r.hit.xyz-r.surface.xyz, b = r.hit.xyz-destination;
    float ad = spatial?length(a):r.spare.z, bd = length(b);
    float ca = spatial?-dot(r.normalW.xyz,normalize(a)):r.spare.w;
    float cb = -dot(r.normalW.xyz,normalize(b));
    // Spatial intentionally does not inherit temporal ratio clamps/rejection.
    if(spatial) return sqrt((ad/bd)*(ad/bd)*clamp(cb/ca,0.f,1e4f));
    float ratio=clamp(ad/bd,1e-4f,1e4f);
    return ratio*ratio*clamp(cb/ca,0.f,1e4f); // Native rejection setting is !true.
}
float3 krtCandidateOrigin(uint2 p,float3 surface,float3 normal)
{
    float3 d=primaryRayDirection(p);
    float3 biased=krtBiasedDepthPosition(surface);
    float3 a=abs(biased); float maxComponent=max(max(a.x,a.y),max(a.z,krtDepth(biased)));
    return biased+(normal-d)*max(1e-4f,maxComponent*1e-6f);
}
float krtNearEnd(float depth) { return depth * (80.f / float(gKrtDim.y) * .5f); }
bool krtValidationFrame() { return gKrtFrame % 3u == 0u; }
// Screen feedback is cosine-integrated incident indirect / pi, never complete B outgoing.
// Local B emission/direct is evaluated exactly once even when screen feedback succeeds.
float3 krtAnalyticDirect(ShadingData sd,IMaterialInstance material,inout SampleGenerator sg)
{
    float3 result=0.f;
#if USE_ANALYTIC_LIGHTS
    for(uint i=0;i<gScene.getLightCount();++i)
    {
        AnalyticLightSample light;
        if(!sampleLight(sd.posW,gScene.getLight(i),sg,light)) continue;
        // sampleLight measures distance from this exact origin. Directional/distant
        // samples use FLT_MAX (kMaxLightDistance), not a finite local endpoint.
        float endpoint=light.distance<kMaxLightDistance?light.distance-max(1e-4f,light.distance*1e-6f):1e4f;
        if(endpoint<=1e-4f) continue;
        RayDesc ray; ray.Origin=sd.posW; ray.Direction=light.dir; ray.TMin=1e-4f; ray.TMax=endpoint;
        ShadowRayPayload payload={}; payload.visible=false;
        fgCountRay(2u);
        TraceRay(gScene.rtAccel,RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH|RAY_FLAG_SKIP_CLOSEST_HIT_SHADER,0xff,1,rayTypeCount,1,ray,payload);
        if(payload.visible) result+=evaluateBRDFCosine(sd,material,light.dir,true,sg)*light.Li;
    }
#endif
    return result;
}
float3 krtTriangleDirect(ShadingData sd,float3 rho,uint2 tracePixel,bool validation)
{
    float3 result=0.f;
#if USE_EMISSIVE_LIGHTS
    uint rng=krtHash3(uint3(tracePixel,validation?0u:(gKrtFrame&31u)));
    float2 u=float2(krtRandom(rng),krtRandom(rng));
    // Native light ownership is a separate seam; Falcor's active triangles supply
    // the local list here. All triangles share the same two random dimensions.
    for(uint i=0;i<gScene.lightCollection.getActiveTriangleCount();++i)
    {
        EmissiveTriangle tri=gScene.lightCollection.getTriangle(gScene.lightCollection.activeTriangles[i]);
        float su0=sqrt(u.x); float b0=1.f-su0,b1=u.y*su0;
        float3 bary=float3(1.f-b0-b1,b0,b1);
        float3 p=tri.posW[0]*bary.x+tri.posW[1]*bary.y+tri.posW[2]*bary.z;
        float3 crossN=cross(tri.posW[1]-tri.posW[0],tri.posW[2]-tri.posW[0]);
        float area2=length(crossN),dist2=dot(p-sd.posW,p-sd.posW);
        // Keep the native area/dist^2/two-cosine estimator and shared RNG, but
        // never normalize degenerate geometry or submit an empty ray interval.
        if(!(area2>0.f) || !(dist2>9e-6f)) continue;
        float deltaLength=sqrt(dist2);
        if(deltaLength-2e-3f<=1e-3f) continue;
        float3 direction=(p-sd.posW)/deltaLength;
        float toPsa=.5f*area2*max(0.f,dot(crossN/area2,-direction))*max(0.f,dot(krtNormal(sd),direction))/(dist2*M_PI);
        if(!(toPsa>0.f)) continue; // Native to_psa > 0 test precedes visibility.
        RayDesc ray; ray.Origin=sd.posW; ray.Direction=direction; ray.TMin=1e-3f; ray.TMax=deltaLength-2e-3f;
        ShadowRayPayload payload={}; payload.visible=false;
        fgCountRay(2u);
        TraceRay(gScene.rtAccel,RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH|RAY_FLAG_SKIP_CLOSEST_HIT_SHADER,0xff,1,rayTypeCount,1,ray,payload);
        if(payload.visible) result+=gScene.materials.evalEmissive(tri.materialID,tri.getTexCoord(bary))*toPsa;
    }
#endif
    return result*lerp(rho,float3(1.f),.04f);
}
float3 krtHitRadiance(float3 origin, ShadingData b, HitInfo hit, float3 direction, float distance, uint2 tracePixel,bool validation,inout SampleGenerator sg)
{
#if FG_FIXED_DEPTH || FG_COMMON_LIGHTING
    return commonGatherHitRadiance(origin, b, direction, distance, sg);
#else
#if KAJIYA_CACHE
    // Match the native two-sided GBuffer policy before constructing either branch.
    b.mtl.setDoubleSided(true);
#else
    if (!b.frontFacing && !b.mtl.isDoubleSided()) return float3(0.f);
#endif
    let material = gScene.materials.getMaterialInstance(b, ExplicitLodTextureSampler(0.f));
    let properties = material.getProperties(b);
    float2 uv = krtUV(b.posW,gKrtViewProj);
    if (gKrtValid && all(uv>=0.f) && all(uv<1.f))
    {
        uint2 p = min(uint2(uv*float2(gKrtDim)),gKrtDim-1u);
        float4 feedback = gKrtReprojected[p];
        if (feedback.w>0.f && gKrtDepth[p]!=0.f &&
            abs(rcp(gKrtDepth[p])/krtDepth(b.posW)-1.f)<.005f)
        {
            // Original on-screen branch: analytic direct + emission, then screen GI.
            // Emissive NEE belongs to off-screen fallback, not this branch.
#if KAJIYA_CACHE
            float3 emission = kjIsSampledEmitter(hit)?float3(0.f):kjSurfaceEmission(b, properties.emission);
#else
            float3 emission = finiteRadiance(properties.emission,0u);
#endif
            float3 local = emission + krtAnalyticDirect(b,material,sg);
            return finiteRadiance(local + properties.diffuseReflectionAlbedo*feedback.xyz,3u);
        }
    }
#if KAJIYA_CACHE && COMMON_CACHE_GATHER
    // Camera-only native pathlength-one seam. Complete WC/SH outgoing payloads
    // never pass through this local-emission adjustment.
    FinalGatherCacheResult cached=commonCacheLookup(origin,b);
    float3 local=(kjIsSampledEmitter(hit)?float3(0.f):kjSurfaceEmission(b,properties.emission))+
        krtAnalyticDirect(b,material,sg)+krtTriangleDirect(b,properties.diffuseReflectionAlbedo,tracePixel,validation);
    return cached.valid?fgComposeRadiance(cached,local,properties.diffuseReflectionAlbedo):local;
#else
    return finalGatherHitRadiance(origin,b,direction,distance,float3(1.f),
        (uint)LobeType::DiffuseReflection,UnpackDDGIVolumeDescGPU(DDGIVolumes[0]),sg);
#endif
#endif
}

KrtSample krtTrace(float3 origin, float3 direction, float maxDistance,uint2 tracePixel,bool validation,inout SampleGenerator sg)
{
    KrtSample r = {};
    r.originM.xyz = origin;
    r.hit = float4(origin+direction*1e4f,0.f);
    r.normalW.xyz = -direction;
    RayDesc ray; ray.Origin=origin; ray.Direction=direction; ray.TMin=0.f; ray.TMax=maxDistance;
    ProbeRayPayload payload={}; payload.hitT=-1.f;
    fgCountRay(validation ? 1u : 0u);
    TraceRay(gScene.rtAccel,RAY_FLAG_NONE,0xff,0,rayTypeCount,0,ray,payload);
    if (payload.hitT<0.f)
        r.radiance.xyz = maxDistance>=1e4f ? evaluateProbeMiss(direction) : float3(0.f);
    else
    {
        ShadingData b=loadTriangleSurface(HitInfo(payload.hit),direction);
        if (validSurface(b))
        {
#if KAJIYA_CACHE && !FG_FIXED_DEPTH && !FG_COMMON_LIGHTING
            b.mtl.setDoubleSided(true);
#endif
            let material=gScene.materials.getMaterialInstance(b,ExplicitLodTextureSampler(0.f));
            r.hit=float4(b.posW,1.f); r.normalW.xyz=material.getProperties(b).guideNormal;
            r.radiance.xyz=krtHitRadiance(origin,b,HitInfo(payload.hit),direction,payload.hitT,tracePixel,validation,sg);
        }
    }
    r.radiance.xyz=finiteRadiance(r.radiance.xyz,3u);
    return r;
}
float4 krtBilinear(Texture2D<float4> texture, float2 uv, uint2 dim)
{
    float2 pixel=uv*float2(dim)-.5f;
    int2 origin=int2(floor(pixel)); float2 f=frac(pixel);
    float4 result=0.f;
    for(uint i=0;i<4u;++i)
    {
        int2 q=clamp(origin+int2(i&1u,i>>1u),int2(0),int2(dim)-1);
        float w=((i&1u)!=0u?f.x:1.f-f.x)*((i&2u)!=0u?f.y:1.f-f.y);
        result+=texture[q]*w;
    }
    return result;
}
float2 krtBilinear(Texture2D<float2> texture, float2 uv, uint2 dim)
{
    float2 pixel=uv*float2(dim)-.5f; int2 origin=int2(floor(pixel)); float2 f=frac(pixel), result=0.f;
    for(uint i=0;i<4u;++i) { int2 q=clamp(origin+int2(i&1u,i>>1u),int2(0),int2(dim)-1);
        result+=texture[q]*((i&1u)!=0u?f.x:1.f-f.x)*((i&2u)!=0u?f.y:1.f-f.y); }
    return result;
}
float krtBilinear(Texture2D<float> texture, float2 uv, uint2 dim)
{
    float2 pixel=uv*float2(dim)-.5f; int2 origin=int2(floor(pixel)); float2 f=frac(pixel); float result=0.f;
    for(uint i=0;i<4u;++i) { int2 q=clamp(origin+int2(i&1u,i>>1u),int2(0),int2(dim)-1);
        result+=texture[q]*((i&1u)!=0u?f.x:1.f-f.x)*((i&2u)!=0u?f.y:1.f-f.y); }
    return result;
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiBridge(uint2 p : SV_DispatchThreadID)
{
    if(!krtInside(int2(p),gKrtDim)) return;
    ShadingData sd; bool valid=krtSurface(p,sd);
    float depth=valid?rcp(krtDepth(sd.posW)):0.f;
    float3 normal=valid?krtNormal(sd):float3(0.f);
    uint4 packed=0u;
    if(valid)
    {
        let material=gScene.materials.getMaterialInstance(sd,ExplicitLodTextureSampler(0.f),primaryMaterialHints());
        let properties=material.getProperties(sd);
        packed=uint4(krtPackColor(properties.diffuseReflectionAlbedo),krtPackNormal(normal),
            krtPackHalf2(float2(properties.roughness,0.f)),krtPackRGB9E5(properties.emission));
    }
    gKrtDepth[p]=depth; gKrtPackedNormal[p]=asfloat(packed);
    float3 geometric=valid?normalize(mul(gScene.camera.data.viewMat,float4(sd.getOrientedFaceNormal(),0.f)).xyz):float3(0.f);
    gKrtGeometricNormal[p]=float4(geometric*.5f+.5f,0.f);
    float3 velocity=0.f;
    if(valid)
    {
        HitInfo hit=HitInfo(gVBuffer[p]);
        float3 previousPosition=gScene.getPrevPosW(hit.getTriangleHit());
        // Native raster_simple_vs uses CURRENT view for both object positions.
        velocity=mul(gScene.camera.data.viewMat,float4(previousPosition-sd.posW,0.f)).xyz;
    }
    gKrtVelocity[p]=float4(velocity,0.f);
    if(all((p&1u)==0u))
    {
        uint2 h=p/2u; ShadingData halfSurface; bool halfValid=krtSurface(krtPixel(h),halfSurface);
        gKrtHalfDepth[h]=halfValid?rcp(krtDepth(halfSurface.posW)):0.f;
        float3 hn=halfValid?krtUnpackNormal(krtPackNormal(krtNormal(halfSurface))):float3(0.f);
        // Native GBuffer packs WORLD normal before view conversion and SNORM extraction.
        gKrtHalfNormal[h]=float4(normalize(mul(gScene.camera.data.viewMat,float4(hn,0.f)).xyz),1.f);
    }
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiReprojectionMap(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 p=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtDim)) return;
    float4 result=0.f;
    if(gKrtDepth[p]!=0.f)
    {
        float2 uv=(float2(p)+.5f)/float2(gKrtDim);
        float3 nowView=mul(gScene.camera.data.viewMat,float4(krtPositionFromDepth(p,gKrtDepth[p]),1.f)).xyz;
        float3 previousInCurrentView=nowView+gKrtVelocity[p].xyz;
        float3 previousWorld=gScene.camera.getPosition()+krtWorldNormal(previousInCurrentView);
        float2 previous=krtUV(previousWorld,gKrtPreviousViewProj);
        float2 motion=floor((previous-uv)*32767.f+.5f)/32767.f;
        previous=uv+motion;
        float3 prevView=mul(gKrtPreviousView,float4(previousWorld,1.f)).xyz;
        float3 n=gKrtGeometricNormal[p].xyz*2.f-1.f;
        float3 prevN=mul(gKrtPreviousView,float4(krtWorldNormal(n),0.f)).xyz;
        float ndotv=dot(n,normalize(nowView));
        float previousNdotV=dot(prevN,normalize(prevView));
        float dz=min(-.2f,n.z);
        float threshold=.001f*(1080.f/float(gKrtDim.y))*(-nowView.z)/max(1e-5f,-ndotv);
        int2 origin=int2(floor(previous*float2(gKrtDim)-.5f));
        uint mask=0u;
        for(uint i=0;i<4u;++i)
        {
            int2 q=origin+int2(i&1u,i>>1u);
            if(!krtInside(q,gKrtDim)) continue;
            float previousDepth=gKrtPreviousDepth[q];
            float previousZ=-rcp(previousDepth);
            if(previousDepth!=0.f && abs(dz*(previousZ-prevView.z))<=threshold) mask|=1u<<i;
        }
        float accuracy=smoothstep(.8f,.95f,previousNdotV/(abs(ndotv)>1e-8f?ndotv:-1e-8f));
        if(any(previous<0.f)||any(previous>1.f)) accuracy=-1.f;
        result=float4(motion,float(mask)/15.f,accuracy);
    }
    gKrtReprojection[p]=result;
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiReproject(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 p=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtDim)) return;
    float4 history=0.f;
    if (gKrtDepth[p]!=0.f)
    {
        float4 reproj=gKrtReprojection[p];
        float2 uv=(float2(p)+.5f)/float2(gKrtDim)+reproj.xy;
        uint mask=uint(reproj.z*15.f+.5f);
        if(gKrtValid && mask!=0u)
        {
            float2 pixel=uv*float2(gKrtDim)-.5f;
            int2 origin=int2(floor(pixel)); float2 f=frac(pixel);
            float weight=0.f;
            for(uint i=0;i<4u;++i)
            {
                if((mask&(1u<<i))==0u) continue;
                int2 q=origin+int2(i&1u,i>>1u);
                if(!krtInside(q,gKrtDim)) continue;
                float w=((i&1u)!=0u?f.x:1.f-f.x)*((i&2u)!=0u?f.y:1.f-f.y);
                history+=gKrtFeedback[q]*w; weight+=w;
            }
            history/=max(1e-5f,weight);
            // Original permits Catmull-Rom sharpening only when this quad and all
            // neighboring validity masks accept all four bilinear samples.
            bool sharpen=mask==15u;
            for(int y=0;y<2;++y) for(int x=0;x<2;++x)
            {
                int2 neighbor=clamp(int2(p)+int2(x,y),int2(0),int2(gKrtDim)-1);
                sharpen=sharpen&&uint(gKrtReprojection[neighbor].z*15.f+.5f)==15u;
            }
            if(sharpen)
            {
                float4 sharp=0.f;
                for(int y=-1;y<=2;++y) for(int x=-1;x<=2;++x)
                {
                    float2 d=abs(float2(x,y)-f);
                    float2 d2=d*d,d3=d2*d;
                    float2 w=float2(d.x<1.f?1.5f*d3.x-2.5f*d2.x+1.f:(d.x<2.f?-.5f*d3.x+2.5f*d2.x-4.f*d.x+2.f:0.f),
                        d.y<1.f?1.5f*d3.y-2.5f*d2.y+1.f:(d.y<2.f?-.5f*d3.y+2.5f*d2.y-4.f*d.y+2.f:0.f));
                    int2 q=clamp(origin+int2(x,y),int2(0),int2(gKrtDim)-1);
                    sharp+=gKrtFeedback[q]*(w.x*w.y);
                }
                history=max(0.f,sharp);
            }
        }
    }
    gKrtReprojected[p]=history;
}
[shader("raygeneration")]
void kjRtdgiValidate()
{
    uint2 c=DispatchRaysIndex().xy;
    KrtSample r={};
    if(gKrtDepth[krtPixel(c)]==0.f) { gKrtValidationPre[c]=1.f; return; }
    if(gKrtValid) r=krtLoadHistory(int2(c));
    r.meta.x=0.f;
    if(krtValidationFrame() && r.primary.w>0.f)
    {
        SampleGenerator sg=SampleGenerator(krtPixel(c),0u);
        KrtSample fresh=krtTrace(r.originM.xyz,normalize(r.hit.xyz-r.originM.xyz),1e4f,c,true,sg);
        float3 old=max(0.f,r.radiance.xyz), now=max(0.f,fresh.radiance.xyz);
        float difference=length(abs(old-now)/max(float3(1e-3f),old+now))/sqrt(3.f);
        r.meta.x=smoothstep(.1f,.5f,difference);
        float previousDistance=length(r.hit.xyz-r.originM.xyz);
        float newDistance=length(fresh.hit.xyz-r.originM.xyz);
        if(abs(newDistance-previousDistance)/max(1e-8f,2.f*previousDistance)<.2f)
        {
            r.radiance.xyz=now;
            float ratio=krtLum(old)/max(1e-8f,krtLum(now));
            r.originM.w*=clamp(ratio,.03f,1.f);
            r.normalW.w*=clamp(ratio*10.f,.01f,1.f);
        }
    }
    gKrtRadianceHistory[c]=r.radiance;
    uint2 raw=gKrtReservoirHistory[c]; raw.y=krtPackHalf2(float2(r.originM.w,r.normalW.w));
    gKrtReservoirHistory[c]=raw;
    gKrtValidationPre[c]=r.meta.x;
}
// Validation is stored with previous-frame reservoirs. Gather it through the
// current reprojection map before spatial smoothing or temporal M clamping.
float krtCurrentInvalidity(uint2 c)
{
    float4 reproj=gKrtReprojection[krtPixel(c)];
    int2 previous=int2(floor(float2(c)+reproj.xy*float2(gKrtDim)*.5f+.5f));
    if(!gKrtValid || !krtInside(previous,gKrtHalfDim)) return 0.f;
    return gKrtValidationPre[previous];
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiInvalidityIntegrate(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 c=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtHalfDim)) return;
    float blurred=0.f,weight=0.f;
    for(int y=-2;y<=2;++y) for(int x=-2;x<=2;++x)
    {
        int2 q=int2(c)+int2(x,y);
        float w=exp2(-.1f*float(x*x+y*y));
        blurred+=(krtInside(q,gKrtHalfDim)?gKrtValidationCurrent[q]:0.f)*w; weight+=w;
    }
    blurred/=weight;
    blurred=lerp(blurred,WaveReadLaneAt(blurred,WaveGetLaneIndex()^2u),.5f);
    blurred=lerp(blurred,WaveReadLaneAt(blurred,WaveGetLaneIndex()^16u),.5f);
    blurred=smoothstep(0.f,1.f,blurred);
    float edge=1.f;
    float centerDepth=gKrtHalfDepth[c];
    for(int y=0;y<=2;++y) for(int x=1;x<=2;++x)
    {
        int2 sample=int2(c)*2+int2(x,y), halfSample=int2(c)+int2(x,y)/2;
        float4 rp=krtInside(sample,gKrtDim)?gKrtReprojection[sample]:float4(0.f);
        float sampleDepth=krtInside(halfSample,gKrtHalfDim)?gKrtHalfDepth[halfSample]:0.f;
        if(rp.w<0.f || abs(centerDepth/max(1e-20f,sampleDepth)-1.f)>.1f) edge=0.f;
        edge*=rp.z==0.f&&sampleDepth!=0.f?1.f:0.f;
    }
    edge=max(edge,WaveReadLaneAt(edge,WaveGetLaneIndex()^1u));
    edge=max(edge,WaveReadLaneAt(edge,WaveGetLaneIndex()^8u));
    blurred=saturate(blurred+edge);
    float4 reproj=gKrtReprojection[min(c*2u,gKrtDim-1u)];
    float2 previous=float2(c)+float2(gKrtDim)*reproj.xy*.5f+.5f;
    SampleGenerator sg=SampleGenerator(c,gKrtFrame);
    float angleOffset=krtU01(krtHash3(uint3(c,gKrtFrame)))*2.f*M_PI,history=0.f;
    if(gKrtValid) for(uint i=0;i<8u;++i)
    {
        float angle=(float(i)+angleOffset)*2.39996323f;
        int2 q=int2(previous+float2(cos(angle),sin(angle))*float(i));
        if(krtInside(q,gKrtHalfDim)) history+=gKrtInvalidityHistory[q].x;
    }
    history/=8.f;
    float raw=gKrtValidationCurrent[c];
    gKrtInvalidityOut[c]=float2(max(history*.75f,blurred),raw);
}
[shader("raygeneration")]
void kjRtdgiCandidate()
{
    uint2 c=DispatchRaysIndex().xy, p=krtPixel(c);
    KrtSample r={};
    if(gKrtHalfDepth[c]!=0.f)
    {
        SampleGenerator sg=SampleGenerator(p,gKrtFrame);
        float2 u=krtBlueNoise(c,gKrtFrame).xy;
        float z=1.f-u.x, radius=sqrt(max(0.f,1.f-z*z)), phi=2.f*M_PI*u.y;
        float3 d=normalize(mul(float3(radius*cos(phi),radius*sin(phi),z),krtBasis(krtWorldNormal(gKrtHalfNormal[c].xyz))));
        float3 surface=krtPositionFromDepth(p,gKrtDepth[p]);
        float3 origin=krtCandidateOrigin(p,surface,krtWorldNormal(gKrtHalfNormal[c].xyz));
        r=krtTrace(origin,d,krtValidationFrame()?krtNearEnd(rcp(gKrtDepth[p])):1e4f,c,false,sg);
        r.surface=float4(surface,rcp(gKrtDepth[p])); r.primary=float4(krtWorldNormal(gKrtHalfNormal[c].xyz),1.f);
        r.originM.w=1.f; r.normalW.w=1.f; // Original uses unit proposal here; resolve supplies 2*cos(theta).
        r.meta.y=sqrt(length(r.hit.xyz-origin));
    }
    float3 outgoing=normalize(r.hit.xyz-r.originM.xyz);
    float cosine=dot(normalize(outgoing-primaryRayDirection(p)),krtWorldNormal(gKrtHalfNormal[c].xyz));
    gKrtCandidateRadiance[c]=float4(r.radiance.xyz,1.f-cosine);
    gKrtCandidateNormal[c]=r.primary.w>0.f?float4(mul(gScene.camera.data.viewMat,float4(r.normalW.xyz,0.f)).xyz,0.f):float4(0.f,0.f,1.f,0.f);
    float pdf=max(0.f,rcp(dot(krtWorldNormal(gKrtHalfNormal[c].xyz),outgoing)*2.f*M_PI));
    gKrtCandidateHit[c]=float4(r.hit.xyz-r.originM.xyz,pdf*(krtValidationFrame()?-1.f:1.f));
    gKrtValidationCurrent[c]=r.primary.w>0.f?krtCurrentInvalidity(c):0.f; // trace_diffuse.rgen:57-61 (pre sky is separately 1).
    gKrtHalfSSAO[c]=krtOcclusion(p);
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiTemporal(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 c=dispatchPixel,p=krtPixel(c);
    if(!krtInside(int2(c),gKrtHalfDim)) return;
    KrtSample fresh=krtLoadCandidate(c), selected=fresh;
    if(fresh.primary.w==0.f) { gKrtReservoirOut[c]=0u; gKrtRadianceOut[c]=float4(0.f,0.f,0.f,-1e4f); gKrtHitNormalOut[c]=0.f; return; }
    uint rng=krtHash3(uint3(c,gKrtFrame));
    float3 receiverOrigin=fresh.originM.xyz;
    float selectedP=krtTarget(fresh,receiverOrigin,fresh.primary.xyz,false);
    float sum=krtValidationFrame()?0.f:selectedP;
    float count=krtValidationFrame()?0.f:1.f;
    if(krtValidationFrame())
    {
        selected={}; selected.hit.xyz=1.f; selected.normalW.xyz=1.f;
        // Native defaults: zero radiance/origin, hit and hit-normal are float3(1).
        selectedP=0.f;
    }
    else
    {
        float hitDistance=length(gKrtCandidateHit[c].xyz);
        gKrtCandidateMetaOut[c]=float4(sqrt(hitDistance),lerp(gKrtCandidateMetaHistory[c].y,sqrt(hitDistance),.05f),0.f,0.f);
    }
    float centerM=0.f, invalidity=gKrtInvalidityOut[c].x;
    float rawInvalidity=gKrtInvalidityOut[c].y;
    const int2 offsets[4]={int2(-1,-1),int2(1,1),int2(-1,1),int2(1,-1)};
    const uint2 xors[4]={uint2(3,3),uint2(2,1),uint2(1,2),uint2(3,3)};
    uint historySamples=gKrtTemporalPermutations?5u:1u;
    if(gKrtValid) for(uint i=0;i<historySamples && count<25.f;++i)
    {
        int2 offset=i==0u?int2(0):offsets[gKrtFrame&3u]+offsets[(i+(gKrtFrame^1u))&3u];
        if(i>0u && all(offset==0)) continue;
        // Motion/validity belongs to the original offset pixel, not the XOR neighbor.
        int2 motionPixel=int2(p)+offset*2;
        if(!krtInside(motionPixel,gKrtDim)) continue;
        float4 reprojection=gKrtReprojection[motionPixel];
        int2 permuted=i==0u?int2(c):int2(uint2(int2(c)+offset)^xors[gKrtFrame&3u]);
        int2 neighbor=permuted+offset;
        if(!krtInside(neighbor,gKrtHalfDim)) continue;
        if(gKrtHalfDepth[neighbor]==0.f) continue;
        if(reprojection.z==0.f) continue;
        // Native nearest-halfres mapping: floor(+.5), independent of rotating phase.
        int2 q=int2(floor(float2(permuted)+reprojection.xy*float2(gKrtDim)*.5f+.5f))+offset;
        if(!krtInside(q,gKrtHalfDim)) continue;
        KrtSample old=krtLoadHistory(q);
        if(old.primary.w==0.f || length(old.originM.xyz-receiverOrigin)>.1f*fresh.surface.w) continue;
        float similarity=max(0.f,dot(krtWorldNormal(gKrtHalfNormal[neighbor].xyz),fresh.primary.xyz));
        if(i>0u && similarity<.2f) continue;
        float relevance=(1.f-smoothstep(0.f,.1f,abs(rcp(gKrtHalfDepth[neighbor])/fresh.surface.w-1.f)))*pow(similarity,4.f);
        old.originM.w=min(old.originM.w,exp2(log2(20.f)*(1.f-sqrt(saturate(rawInvalidity)))))*relevance;
        if(i==0u) centerM=old.originM.w;
        krtMerge(selected,old,krtTarget(old,receiverOrigin,fresh.primary.xyz,false),
            krtJacobian(old,receiverOrigin,false),krtRandom(rng),sum,count,selectedP);
    }
    krtFinish(selected,sum,count,selectedP);
    selected.originM.w=centerM+.5f; // Original deliberately slows accumulation/kernel tightening.
    selected.surface=fresh.surface; selected.primary=fresh.primary;
    selected.meta.x=invalidity;
    // Native temporal payload is this pixel even when it selected an old ray.
    // Spatial passes must retain this spx rather than replacing it with receiver q.
    selected.spare.xy=float2(c);
    krtStoreTemporal(c,selected);
}
// The last spatial pass uses six-step screen visibility, not a hardware shadow ray.
// Adapt the original inverse-depth test to Falcor's geometry-derived linear view depth.
float krtScreenVisibility(float3 start, float3 endpoint, float maxDistance)
{
    float3 segment=endpoint-start;
    float len=length(segment);
    if(len<=1e-6f) return 1.f;
    float3 end=start+segment*min(1.f,maxDistance/len);
    float2 a=krtUV(start,gKrtViewProj), b=krtUV(end,gKrtViewProj);
    float2 startCS=(a-.5f)*float2(2.f,-2.f), endCS=(b-.5f)*float2(2.f,-2.f);
    float pixelLength=length((b-a)*float2(gKrtHalfDim));
    uint steps=min(6u,uint(floor(pixelLength/2.f)));
    if(steps==0u) return 1.f;
    // Original reversed-infinite depth is proportional to 1/viewZ. The common
    // proportionality cancels in inverse_depth_relative_diff and comparison.
    float startZ=rcp(krtDepth(start)), endZ=rcp(krtDepth(end));
    float depthStepPerZ=(endZ-startZ)/max(1e-8f,length(endCS-startCS));
    float visibility=1.f;
    for(uint i=0;i<steps;++i)
    {
        float t=(float(i)+.5f)/float(steps);
        float2 cs=lerp(startCS,endCS,t);
        float inverseDepth=lerp(startZ,endZ,t);
        float2 uv=cs*float2(.5f,-.5f)+.5f;
        if(any(uv<0.f)||any(uv>=1.f)) continue;
        // Original sample lattice: floor(fullres UV - phase), align to even,
        // then add phase. Clamp bounds rather than relying on OOB loads.
        int2 lattice=int2(floor(uv*float2(gKrtDim)-float2(krtPhase())));
        lattice=(lattice & ~int2(1))+int2(krtPhase());
        if(!krtInside(lattice,gKrtDim)) continue;
        if(gKrtHalfDepth[uint2(lattice)/2u]!=0.f)
        {
            float2 quantizedCS=((float2(lattice)+.5f)/float2(gKrtDim)-.5f)*float2(2.f,-2.f);
            float biased=startZ+depthStepPerZ*length(quantizedCS-startCS);
            float screenDepth=gKrtHalfDepth[uint2(lattice)/2u];
            if(screenDepth>biased)
            {
                float difference=abs(max(1e-20f,inverseDepth)/max(1e-20f,screenDepth)-1.f);
                visibility*=smoothstep(.025f,.05f,difference);
            }
        }
    }
    return visibility;
}
float krtNormalInfluence(float x)
{
    return x<-.5f?0.f:(x+.5f)*(x+.5f)/2.f;
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiSpatial(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 c=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtHalfDim)) return;
    // Receiver geometry is independent of whether the center owns a sample.
    // Native kernel narrowing reads raw M even when payload zero skips reuse.
    KrtSample center={}, selected={};
    krtReceiver(center,c);
    center.originM.w=krtUnpackHalf2(gKrtReservoirInput[c].y).x;
    if(center.primary.w==0.f) { gKrtReservoirSpatialOut[c]=0u; return; }
    uint rng=krtHash3(uint3(c,gKrtFrame+gKrtPass*123u));
    uint samples=gKrtPass==0u?8u:5u;
    float maxM=gKrtPass==0u?20.f:160.f;
    // Original SSAO is ambient visibility (open=1), despite its ambiguous name.
    // Without its horizon producer, use visibility=1, leaving near-field split active.
    float centerOcclusion=gKrtHalfSSAO[c];
    float tightness=1.f-centerOcclusion;
    tightness=lerp(tightness,1.f,.5f*smoothstep(maxM*.5f,maxM,center.originM.w));
    float radius=gKrtPass==0u?lerp(32.f,12.f,tightness):lerp(16.f,6.f,tightness);
    float2 edge=min(float2(c),float2(gKrtHalfDim)-float2(c));
    float2 kernel=min(float2(radius),edge*(center.originM.w<10.f?100.f:1.25f));
    float radialOffset=krtRandom(rng);
    uint2 angleSeed=c>>(gKrtPass==0u?3u:2u);
    float angleOffset=krtU01(krtHash3(uint3(angleSeed,gKrtFrame*2u+gKrtPass)))*2.f*M_PI;
    float sum=0.f,count=0.f,selectedP=0.f;
    for(uint i=0;i<samples;++i)
    {
        float angle=(float(i)+angleOffset)*2.39996323f;
        float2 radiusXY=i==0u?float2(0.f):sqrt((float(i)+radialOffset)/float(samples))*kernel;
        int2 q=int2(c)+int2(float2(cos(angle),sin(angle))*radiusXY);
        if(!krtInside(q,gKrtHalfDim)) continue;
        KrtSample r=krtLoadSpatial(q,false);
        if(r.primary.w==0.f) continue;
        float relevance=krtNormalInfluence(dot(r.primary.xyz,center.primary.xyz))/krtNormalInfluence(1.f);
        relevance*=1.f-abs(gKrtHalfSSAO[q]-centerOcclusion);
        if(i!=0u) relevance*=1.f-smoothstep(0.f,gKrtPass==0u?.15f:.1f,
            abs(max(.3f,mul(gScene.camera.data.viewMat,float4(center.primary.xyz,0.f)).z)*(r.surface.w/center.surface.w-1.f)));
        float visibility=1.f;
        if(gKrtPass==1u)
        {
            // Native measures spx-to-center screen displacement at center depth,
            // not the intermediate receiver nor the historical ray origin.
            uint2 sourcePixel=krtPixel(uint2(r.spare.xy));
            float3 sourceRay=primaryRayDirection(sourcePixel);
            float3 sourceViewRay=mul(gScene.camera.data.viewMat,float4(sourceRay,0.f)).xyz;
            float3 atCenterDepth=gScene.camera.getPosition()+sourceRay*(center.surface.w/max(1e-8f,-sourceViewRay.z));
            visibility=krtScreenVisibility(center.surface.xyz,r.hit.xyz,3.f*length(atCenterDepth-center.surface.xyz));
        }
        r.originM.w=min(r.originM.w,500.f)*relevance;
        krtMerge(selected,r,krtTarget(r,center.surface.xyz,center.primary.xyz,true),
            visibility*(i==0u?1.f:krtJacobian(r,center.surface.xyz,true)),krtRandom(rng),sum,count,selectedP);
    }
    krtFinish(selected,sum,count,selectedP);
    selected.surface=center.surface; selected.primary=center.primary;
    gKrtReservoirSpatialOut[c]=krtRaw(selected);
}
float krtResolveWeight(float3 n, KrtSample r, float depth)
{
    float cosine=saturate(dot(n,r.primary.xyz));
    float denom=cosine*cosine*(.01f-1.f)+1.f;
    float weight=.01f/(denom*denom);
    float nz=mul(gScene.camera.data.viewMat,float4(n,0.f)).z;
    return weight*exp2(-200.f*abs(nz*(r.surface.w/depth-1.f)));
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiResolve(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 p=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtDim)) return;
    if(gKrtDepth[p]==0.f) { gKrtResolved[p]=0.f; return; }
    uint quad=(((p.x&1u)|(p.y&1u)*2u)+krtHash1(gKrtFrame))&3u;
    float angleOffset=krtBlueNoise(p,gKrtFrame).x*2.f*M_PI;
    float quadAngle=float(quad)*(.5f*M_PI);
    float3 receiver=krtPositionFromDepth(p,gKrtDepth[p]);
    float nearEnd=krtNearEnd(rcp(gKrtDepth[p]));
    float3 nearSum=0.f, farSum=0.f; float nearWeight=0.f, farWeight=0.f;
    bool sharpen=false;
    // Visibility=1 fallback keeps near-field transport active; caller can provide
    // original-style horizon AO to restore contact steering.
    const float nearInfluence=krtOcclusion(p);
    for(uint i=0;i<4u;++i)
    {
        float angle=(float(i)+angleOffset)*2.39996323f+quadAngle;
        float radius=pow(float(i),.666f)+.4f;
        int2 q=int2(floor(float2(p)*.5f+float2(cos(angle),sin(angle))*radius));
        if(!krtInside(q,gKrtHalfDim)) continue;
        KrtSample r=krtLoadCandidate(uint2(q));
        if(r.primary.w==0.f) continue;
        // Native near resolve adds candidate offset to UNBIASED phase receiver,
        // not the biased secondary trace origin used by temporal initialization.
        r.hit.xyz=r.surface.xyz+gKrtCandidateHit[q].xyz;
        float3 segment=r.hit.xyz-receiver;
        float attenuation=1.f-smoothstep(nearEnd*.5f,nearEnd,length(segment));
        float w=krtResolveWeight(krtPrimaryNormal(p),r,rcp(gKrtDepth[p]));
        nearSum+=r.radiance.xyz*(2.f*max(0.f,dot(krtPrimaryNormal(p),normalize(segment))))*attenuation*nearInfluence*w;
        nearWeight+=w; sharpen=sharpen||(attenuation>.9f && nearInfluence>0.f);
    }
    for(uint i=0;i<4u;++i)
    {
        float angle=(float(i)+angleOffset)*2.39996323f+quadAngle;
        float radius=(pow(float(i),.666f)+.4f)*(sharpen?.5f:1.f);
        int2 q=int2(floor(float2(p)*.5f+float2(cos(angle),sin(angle))*radius));
        if(!krtInside(q,gKrtHalfDim)) continue;
        KrtSample r=krtLoadSpatial(q,true);
        if(r.primary.w==0.f) continue;
        float3 segment=r.hit.xyz-receiver;
        float atten=smoothstep(nearEnd*.5f,nearEnd,length(segment));
        float w=krtResolveWeight(krtPrimaryNormal(p),r,rcp(gKrtDepth[p]));
        w*=exp2(-20.f*abs(krtOcclusion(p)-krtOcclusion(krtPixel(uint2(q)))));
        farSum+=r.radiance.xyz*(2.f*max(0.f,dot(krtPrimaryNormal(p),normalize(segment))))*r.normalW.w*lerp(1.f,atten,nearInfluence)*w;
        farWeight+=w;
    }
    gKrtResolved[p]=float4(nearSum/max(1e-20f,nearWeight)+farSum/max(1e-20f,farWeight),1.f);
#if OUTPUT_RESTIR_DEBUG
    float3 diagnosticAlbedo=krtUnpackColor(asuint(gKrtPackedNormal[p].x))*gIntensity;
    gRestirDebug[p]=float4(krtLum(nearSum/max(1e-20f,nearWeight)*diagnosticAlbedo),
        krtLum(farSum/max(1e-20f,farWeight)*diagnosticAlbedo),nearWeight,farWeight);
#endif
}
float3 krtWorking(float3 rgb)
{
    float y=dot(rgb,float3(.2126f,.7152f,.0722f));
    float cb=dot(rgb,float3(-.1146f,-.3854f,.5f));
    float cr=dot(rgb,float3(.5f,-.4542f,-.0458f));
    return float3(y,cb,cr)*sqrt(max(0.f,y))/max(1e-8f,y);
}
float3 krtLinear(float3 value)
{
    value*=value.x;
    return max(0.f,float3(value.x+1.5748f*value.z,value.x-.1873f*value.y-.4681f*value.z,value.x+1.8556f*value.y));
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiTemporalFilter(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 p=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtDim)) return;
    float4 current=gKrtResolved[p];
    if(current.w==0.f) { gKrtFeedbackOut[p]=0.f; gKrtMomentsOut[p]=0.f; gKrtFiltered[p]=0.f; return; }
    float3 center=krtWorking(current.xyz);
    float4 old=gKrtReprojected[p]; float3 hist=krtWorking(old.xyz);
    float3 sum=0.f,sum2=0.f; float wsum=0.f,histSum=0.f,histSum2=0.f,histDifference=0.f;
    for(int y=-2;y<=2;++y) for(int x=-2;x<=2;++x)
    {
        int2 q=int2(p)+int2(x,y);
        bool inside=krtInside(q,gKrtDim);
        float3 v=krtWorking(inside?gKrtResolved[q].xyz:float3(0.f));
        float weight=exp(-3.f*float(x*x+y*y)/9.f);
        sum+=v*weight; sum2+=v*v*weight; wsum+=weight;
        float historyLuma=krtWorking(inside?gKrtReprojected[q].xyz:float3(0.f)).x;
        histSum+=historyLuma*weight;
        histSum2+=historyLuma*historyLuma*weight;
        histDifference+=abs(v.x-historyLuma)/max(1e-5f,v.x+historyLuma)*weight;
    }
    float3 mean=sum/wsum, dev=sqrt(max(0.f,sum2/wsum-mean*mean));
    histSum/=wsum; histSum2/=wsum; histDifference/=wsum;
    float historyDeviation=sqrt(abs(histSum2-histSum*histSum)); // Original tracked diagnostic; no active weighting.
    float2 uv=(float2(p)+.5f)/float2(gKrtDim)+gKrtReprojection[p].xy;
    float2 moments=krtBilinear(gKrtMoments,uv,gKrtDim);
    float centerLuma=center.x+(histSum-mean.x);
    gKrtMomentsOut[p]=max(0.f,lerp(moments,float2(centerLuma,centerLuma*centerLuma),.25f));
    float temporalDev=sqrt(max(0.f,moments.y-moments.x*moments.x));
    float change=abs(histSum-mean.x)/max(1e-8f,histSum+mean.x);
    uint2 c=min(p/2u,gKrtHalfDim-1u);
    float invalidity=saturate(sqrt(gKrtInvalidityOut[c].x)*4.f);
    float reprojectionAccuracy=saturate(gKrtReprojection[p].w);
    float box=max(.5f,lerp(.25f,2.f,1.f-invalidity)*lerp(.333f,1.f,reprojectionAccuracy)*2.f);
    float3 clamped=clamp(hist,center-dev*box,center+dev*box);
    float maxSamples=lerp(32.f,4.f,smoothstep(.1f,1.f,.05f*change/max(1e-8f,temporalDev)))*lerp(1.f,.5f,invalidity);
    float count=old.w>0.f?min(maxSamples,old.w):0.f;
    float3 output=krtLinear(lerp(clamped,center,1.f/(1.f+count)));
    gKrtFeedbackOut[p]=float4(output,count+1.f);
    // Original display-filter validity grows with history; feedback itself retains count.
    gKrtFiltered[p]=float4(output,saturate((count+1.f)*lerp(1.f,.5f,invalidity)*(1.f-smoothstep(0.f,.3f,change))/32.f));
}
// AO-only branch of the original ssgi/ssgi.hlsl horizon integral.
float krtFastAcos(float x)
{
    float a=abs(x);
    float root=asfloat(0x1fbd1df5u+(asuint(max(0.f,1.f-a))>>1u));
    float v=(-.156583f*a+M_PI*.5f)*root;
    return x>=0.f?v:M_PI-v;
}
float krtArc(float h, float n) { return .25f*(-cos(2.f*h-n)+cos(n)+2.f*h*sin(n)); }
float3 krtView(float3 p) { return mul(gScene.camera.data.viewMat,float4(p,1.f)).xyz; }
float3 krtViewAtDepth(float2 uv, float depth)
{
    // Pinhole projection bridge, including asymmetric projection offsets.
    float2 cs=(uv-.5f)*float2(2.f,-2.f);
    return float3((cs.x+gScene.camera.data.projMat[0][2])*depth/gScene.camera.data.projMat[0][0],
        (cs.y+gScene.camera.data.projMat[1][2])*depth/gScene.camera.data.projMat[1][1],-depth);
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiAOTrace(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 c=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtHalfDim)) return;
    // Native horizon uses phase-sampled half-depth at halfres-center UV,
    // but its center normal comes from the unphased fullres GBuffer at 2*c.
    uint2 p=krtPixel(c);
    if(gKrtHalfDepth[c]==0.f) { gKrtAORaw[c]=0.f; return; }
    float2 centerUV=(float2(c)+.5f)/float2(gKrtHalfDim);
    float3 center=krtViewAtDepth(centerUV,rcp(gKrtHalfDepth[c])), v=-normalize(center);
    float3 n=normalize(mul(gScene.camera.data.viewMat,float4(krtUnpackNormal(asuint(gKrtPackedNormal[min(c*2u,gKrtDim-1u)].y)),0.f)).xyz);
    const float rotations[6]={60.f,300.f,180.f,240.f,120.f,0.f};
    const float offsets[4]={0.f,.5f,.25f,.75f};
    float spatial=float(((((c.x+c.y)&3u)<<2u)+(c.x&3u)))/16.f;
    float angle=frac(spatial+rotations[gKrtFrame%6u]/360.f)*M_PI;
    float offset=frac(float((c.y-c.x)&3u)*.25f+offsets[(gKrtFrame/6u)%4u]);
    float csRadius=min(.4f,60.f/float(gKrtHalfDim.y));
    float2 csDirection=float2(cos(angle)*float(gKrtDim.y)/float(gKrtDim.x),sin(angle))*csRadius;
    // Projection bridge: use camera projection scale to convert screen radius to view scale.
    float projectionY=gScene.camera.data.projMat[1][1];
    float radius=csRadius/(.5f/max(1e-8f,-center.z)*projectionY);
    float2 viewDirection=float2(csDirection.x/gScene.camera.data.projMat[0][0],csDirection.y/projectionY);
    float3 sliceNormal=normalize(cross(v,float3(viewDirection,0.f)));
    float3 projected=n-sliceNormal*dot(sliceNormal,n);
    float sliceWeight=length(projected);
    if(sliceWeight<1e-6f) { gKrtAORaw[c]=0.f; return; }
    projected/=sliceWeight;
    float normalAngle=krtFastAcos(clamp(dot(projected,v),-1.f,1.f))*sign(dot(viewDirection,projected.xy-v.xy));
    float horizon[2]={cos(normalAngle-M_PI*.5f),cos(normalAngle+M_PI*.5f)};
    for(uint side=0;side<2u;++side)
    {
        int2 previous=int2(c);
        for(uint i=0;i<6u;++i)
        {
            float t=float(i)+(side==0u?offset:1.f-offset);
            float2 uv=centerUV+csDirection*float2(.5f,-.5f)*(side==0u?-1.f:1.f)*(t/6.f);
            int2 q=int2(float2(gKrtHalfDim)*uv);
            if(all(q==previous)) continue;
            previous=q;
            if(!krtInside(q,gKrtHalfDim)) continue;
            if(gKrtHalfDepth[q]==0.f) continue;
            float3 delta=krtViewAtDepth(uv,rcp(gKrtHalfDepth[q]))-center;
            float distance=length(delta);
            if(distance>1e-6f && distance<radius)
            {
                float theta=dot(delta,v)/distance;
                if(theta>horizon[side]) horizon[side]=lerp(horizon[side],theta,1.f-smoothstep(0.f,1.f,distance/radius));
            }
        }
    }
    float h1=-krtFastAcos(clamp(horizon[0],-1.f,1.f)),h2=krtFastAcos(clamp(horizon[1],-1.f,1.f));
    float hp1=normalAngle+max(h1-normalAngle,-M_PI*.5f);
    float hp2=normalAngle+min(h2-normalAngle,M_PI*.5f);
    float visibility=max(0.f,krtArc(hp1,normalAngle)+krtArc(hp2,normalAngle))*sliceWeight;
    gKrtAORaw[c]=visibility;
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiAOSpatial(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 c=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtHalfDim)) return;
    if(gKrtHalfDepth[c]==0.f) { gKrtAOFiltered[c]=0.f; return; }
    float sum=gKrtAORaw[c].x,weight=1.f;
    for(int y=-1;y<=1;++y) for(int x=-1;x<=1;++x)
    {
        if(x==0&&y==0) continue;
        int2 q=int2(c)+int2(x,y); if(!krtInside(q,gKrtHalfDim)) continue;
        if(gKrtHalfDepth[q]==0.f) continue;
        float w=exp2(-200.f*abs(1.f-gKrtHalfDepth[c]/gKrtHalfDepth[q]))*pow(max(0.f,dot(gKrtHalfNormal[c].xyz,gKrtHalfNormal[q].xyz)),4.f);
        sum+=gKrtAORaw[q].x*w; weight+=w;
    }
    gKrtAOFiltered[c]=sum/max(1e-5f,weight);
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiAOUpsample(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 p=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtDim)) return;
    if(gKrtDepth[p]==0.f) { gKrtAOFull[p]=0.f; return; }
    float sum=0.f,weight=0.f;
    for(int y=-1;y<=1;++y) for(int x=-1;x<=1;++x)
    {
        int2 q=int2(p/2u)+int2(x,y); if(!krtInside(q,gKrtHalfDim)) continue;
        // Native upsample rejection uses unphased fullres depth, not half-depth.
        if(gKrtDepth[uint2(q)*2u]==0.f) continue;
        float w=exp2(-200.f*abs(1.f-gKrtDepth[p]/gKrtDepth[uint2(q)*2u]))*exp(-float(x*x+y*y));
        sum+=gKrtAOFiltered[q].x*w; weight+=w;
    }
    gKrtAOFull[p]=weight>1e-6f?sum/weight:gKrtAOFiltered[p/2u];
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiAOTemporal(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 p=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtDim)) return;
    float center=gKrtAOFull[p];
    float2 uv=(float2(p)+.5f)/float2(gKrtDim)+gKrtReprojection[p].xy;
    float history=krtBilinear(gKrtAOHistory,uv,gKrtDim);
    float sum=0.f,sum2=0.f,weight=0.f;
    for(int y=-2;y<=2;++y) for(int x=-2;x<=2;++x)
    {
        int2 q=int2(p)+int2(x,y)*2;
        float v=krtInside(q,gKrtDim)?gKrtAOFull[q]:0.f,w=exp(-3.f*float(x*x+y*y)/9.f);
        sum+=v*w; sum2+=v*v*w; weight+=w;
    }
    float mean=sum/weight,dev=sqrt(max(0.f,sum2/weight-mean*mean));
    float midpoint=lerp(center,mean,.25f);
    float result=lerp(clamp(history,midpoint-dev*2.5f,midpoint+dev*2.5f),center,1.f/8.f);
    gKrtAOHistoryOut[p]=result;
    gKrtAOFinal[p]=saturate(result);
}
// Reuse the RTDGI motion and depth-tested tap mask. Probe lighting (including
// its moving-hit signal) is unavailable here, so track the AO age per pixel.
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiLumenAOTemporal(uint2 p : SV_DispatchThreadID)
{
    if (!krtInside(int2(p),gKrtDim)) return;
    float4 current = gLspAOFull[p];
    float visibility = current.w, age = 0.f;
    float4 reproj = gKrtReprojection[p];
    uint mask = uint(reproj.z * 15.f + .5f);
    if (gKrtValid && mask != 0u && reproj.w >= 0.f)
    {
        float2 uv = (float2(p) + .5f) / float2(gKrtDim) + reproj.xy;
        float2 coord = uv * float2(gKrtDim) - .5f, f = frac(coord);
        int2 base = int2(floor(coord));
        float2 history = 0.f;
        float weight = 0.f;
        for (uint i = 0; i < 4u; ++i)
        {
            int2 q = base + int2(i & 1u, i >> 1u);
            if ((mask & (1u << i)) == 0u || !krtInside(q,gKrtDim)) continue;
            float w = ((i & 1u) ? f.x : 1.f-f.x) * ((i & 2u) ? f.y : 1.f-f.y);
            history += gKrtLumenAOHistory[q] * w;
            weight += w;
        }
        if (weight > 1e-5f)
        {
            history /= weight;
            age = min(history.y + 1.f, 32.f);
            visibility = lspBlendAO(p,float4(0.f,0.f,0.f,history.x),current,rcp(1.f+age)).w;
        }
    }
    // Every pixel is overwritten, including background. Reset frames never read old history.
    gKrtLumenAOOut[p] = float2(visibility,age);
    gKrtAOFinal[p] = saturate(visibility);
}
float3 krtCrunch(float3 v) { return v/(max(v.x,max(v.y,v.z))+1.f); }
float3 krtUncrunch(float3 v) { return v/max(1e-6f,1.f-max(v.x,max(v.y,v.z))); }
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiSpatialFilter(uint2 dispatchPixel : SV_DispatchThreadID)
{
    uint2 p=dispatchPixel;
    if(!krtInside(int2(dispatchPixel),gKrtDim)) return;
    if(gKrtDepth[p]==0.f) { gKrtSpatialFiltered[p]=0.f; return; }
    float4 center=gKrtFiltered[p];
    if(center.w==1.f) { gKrtSpatialFiltered[p]=float4(center.xyz,1.f); return; }
    float3 sum=krtCrunch(center.xyz); float weight=1.f;
    float radius=sqrt(lerp(256.f,4.f,center.w));
    uint count=clamp(uint(exp2(4.f*(1.f-center.w)*(1.f-center.w))),2u,8u);
    float angleOffset=float((gKrtFrame*23u)%32u)*2.f*M_PI+krtIGN(p)*M_PI;
    for(uint i=1;i<8u;++i)
    {
        if(i>=count) continue;
        float angle=(float(i)+angleOffset)*2.39996323f;
        float r=pow(float(i),.666f)*radius/pow(7.f,.666f);
        int2 q=int2(float2(p)+float2(cos(angle),sin(angle))*r);
        if(!krtInside(q,gKrtDim)) continue;
        if(gKrtDepth[q]==0.f) continue;
        float nz=abs((gKrtGeometricNormal[p].xyz*2.f-1.f).z);
        // Native reversed-depth center/sample equals linear sample/center.
        float w=exp2(-100.f*abs(nz*(gKrtDepth[p]/gKrtDepth[q]-1.f)));
        w*=exp2(-20.f*abs(krtOcclusion(p)-krtOcclusion(uint2(q))));
        sum+=krtCrunch(gKrtFiltered[q].xyz)*w; weight+=w;
    }
    gKrtSpatialFiltered[p]=float4(finiteRadiance(krtUncrunch(sum/weight),3u),1.f);
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtdgiComposite(uint2 p : SV_DispatchThreadID)
{
    if(!krtInside(int2(p),gKrtDim)||gKrtDepth[p]==0.f) return;
    float3 gi=gKrtSpatialFiltered[p].xyz; // Mandatory native RGBA16 output boundary.
    float3 albedo=krtUnpackColor(asuint(gKrtPackedNormal[p].x));
    // The Lumen alternative disables the native AO guide and attenuates
    // filtered GI once. Direct light, emission and GI feedback are unchanged.
    if (gKrtLumenAO)
    {
#if KAJIYA_RTDGI_OCCLUSION
        float visibility = saturate(gKrtOcclusion[p]);
#else
        float visibility = gKrtAOFinal[p];
#endif
        gi *= lspAOMultiBounce(min(albedo,.5f),visibility);
    }
    float3 indirect=gi*albedo*gIntensity;
    float3 direct=gOutputColor[p].xyz;
    gOutputColor[p]=float4(direct+indirect,1.f);
#if OUTPUT_INDIRECT
    gOutputIndirect[p] += float4(indirect,0.f);
#endif
#if OUTPUT_GATHER_DIFFUSE
    gOutputGatherDiffuse[p]=float4(indirect,1.f);
#endif
#if OUTPUT_DIFFUSERADIANCEHITDIST
    gDiffuseRadianceHitDist[p]=float4(gi,0.f);
#endif
}
#endif
