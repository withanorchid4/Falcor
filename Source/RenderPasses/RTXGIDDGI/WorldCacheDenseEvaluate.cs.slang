// Deliberately standalone: no training shader, writable cache, diagnostics or RNG state.
import Scene.RaytracingInline;
import Scene.Intersection;
import Scene.Material.ShadingUtils;
import Rendering.Lights.LightHelpers;
import Utils.Math.MathHelpers;
import Utils.Geometry.GeometryHelpers;
#include "Utils/Math/MathConstants.slangh"
#if DENSE_CACHE == 0
#if WC_ADAPTIVE
#include "WorldCacheAdaptive.slangh"
StructuredBuffer<uint2> gKeys;
#else
StructuredBuffer<uint> gKeys;
#endif
Buffer<float4> gLighting;
#elif DENSE_CACHE == 1
#if DENSE_SHARC_COMPACT
#define DenseSharcKey uint
#else
#define DenseSharcKey uint64_t
#endif
StructuredBuffer<DenseSharcKey> gSharcHashRead;
StructuredBuffer<uint4> gSharcResolvedRead;
#elif DENSE_CACHE == 2
ByteAddressBuffer gKjGridRead;
StructuredBuffer<uint> gKjReadyRead;
StructuredBuffer<float4> gKjSHRead;
#endif
RWTexture2D<float4> gOutput; // Cache-only contribution, misses zero.
RWTexture2D<float4> gFallbackOutput; // Live miss fallback contribution, never mixed into cache-only.
RWTexture2D<float> gCoverage; // Cache-valid sample count / ALL requested samples.
cbuffer EvaluateCB
{
    uint2 gDim;
    uint gSamples;
    uint gSequence;
    float3 gCamera;
    float gDistanceScaleSq;
    float3 gSnappedCamera;
    float gMinCell;
    int3 gSnappedCell;
    uint gSize;
    float gTraceDistance;
    float gSharcScale;
    float gSharcLevelBias;
    uint gKjLinearSH;
    int4 gKjOrigin[12];
};
uint denseHash(uint key)
{
    uint h=key+374761393u;
    h=668265263u*((h<<17)|(h>>15));
    h=2246822519u*(h^(h>>15)); h=3266489917u*(h^(h>>13));
    return h^(h>>16);
}
#if DENSE_CACHE == 0
int4 denseCell(float3 p, out float width)
{
    float3 biased=p+.0001f;
    float3 relative=biased-gCamera;
    uint level=uint(clamp(.5f*log2(max(dot(relative,relative)*gDistanceScaleSq,1e-30f)),0.f,23.f));
    int3 finest=gSnappedCell+int3(floor((biased-gSnappedCamera)/gMinCell));
    width=gMinCell*exp2(float(level));
    // Keep the unwrapped signed cell for display. Only the low 8 bits enter the key.
    return int4(finest>>int(level),int(level));
}
uint denseNormalBin(float3 n)
{
    float3 a=abs(n);
    uint axis=a.x>=a.y && a.x>=a.z?0u:(a.y>=a.z?1u:2u);
    return axis*2u+(n[axis]<0.f?1u:0u);
}
int denseReadWC(float3 p,int4 address,uint bin,out float3 value,out uint refined)
{
    uint3 cell=uint3(address.xyz);
    uint level=uint(address.w), face=bin+1u;
    uint key=(cell.x&255u)|((cell.y&255u)<<8)|((cell.z&255u)<<16)|(level<<24)|(face<<29);
    refined = 0u;
    uint index=denseHash(key)>>12;
    value=0.f;
    for(uint i=0u;i<4u;++i)
    {
        uint slot=(index+i)&(gSize-1u);
#if WC_ADAPTIVE
        uint2 stored = gKeys[slot];
        if (stored.x == key && (stored.y & kWCChildMask) == 0u)
        {
            uint flags = stored.y >> 24;
            uint levels = flags & kWCDepthMask;
            if (levels > 0u)
            {
                uint subcell = wcSubcell(p, gMinCell * float(1u << level), levels);
                uint start = denseHash(wcAdaptiveHashInput(key,subcell)) >> 12;
                for (uint j=0u;j<4u;++j)
                {
                    uint child = (start+j)&(gSize-1u);
                    uint2 childKey = gKeys[child];
                    if (childKey.x == key && (childKey.y & kWCChildMask) == subcell)
                    {
                        slot = child;
                        refined = levels;
                        break;
                    }
                }
            }
            value=gLighting[slot].rgb*16.f;
            return int(slot);
        }
#else
        if(gKeys[slot]==key) { value=gLighting[slot].rgb*16.f; return int(slot); }
#endif
    }
    return -1;
}
#elif DENSE_CACHE == 1
// Read-only mirror of pinned SDK HashGridComputeSpatialHash/Find and
// SharcGetCachedRadiance: no SDK UAV structs or compact atomic "loads".
uint denseJenkins(uint a)
{
    a=(a+0x7ed55d16u)+(a<<12); a=(a^0xc761c23cu)^(a>>19);
    a=(a+0x165667b1u)+(a<<5); a=(a+0xd3a2646cu)^(a<<9);
    a=(a+0xfd7046c5u)+(a<<3); return (a^0xb55a4f09u)^(a>>16);
}
#if DENSE_SHARC_COMPACT
static const uint bits=8u, levelBits=5u;
#else
static const uint bits=17u, levelBits=9u;
#endif
int4 denseCell(float3 p, out float width)
{
    p+=1e-4f;
    float3 offset=gCamera-p;
    uint level=uint(clamp(.5f*log2(max(dot(offset,offset),1e-10f))+gSharcLevelBias,1.f,float((1u<<levelBits)-1u)));
    width=exp2(float(level)-gSharcLevelBias)*rcp(gSharcScale);
    return int4(int3(floor(p*rcp(width))),int(level));
}
uint denseNormalBin(float3 n)
{
    return (n.x+1e-3f>=0.f?0u:1u)+(n.y+1e-3f>=0.f?0u:2u)+(n.z+1e-3f>=0.f?0u:4u);
}
int denseReadSlot(int4 address,uint normalBits,out float3 value)
{
    value=0.f;
    uint3 position=uint3(address.xyz);
    uint level=uint(address.w);
    DenseSharcKey mask=DenseSharcKey((1u<<bits)-1u);
    DenseSharcKey key=(DenseSharcKey(position.x)&mask)|((DenseSharcKey(position.y)&mask)<<bits)|((DenseSharcKey(position.z)&mask)<<(bits*2u))|(DenseSharcKey(level)<<(bits*3u));
    key|=DenseSharcKey(normalBits)<<(bits*3u+levelBits);
    uint hash=denseJenkins(uint(key));
#if !DENSE_SHARC_COMPACT
    hash^=denseJenkins(uint(key>>32));
#endif
    uint base=hash%(gSize-16u+1u);
    for(uint i=0u;i<16u;++i)
    {
        if(gSharcHashRead[base+i]!=key) continue;
        uint4 raw=gSharcResolvedRead[base+i];
        float count=f16tof32(raw.y>>16);
        if(!(count>0.f)) return -1;
        value=float3(f16tof32(raw.x&65535u),f16tof32(raw.x>>16),f16tof32(raw.y&65535u));
        return int(base+i);
    }
    return -1;
}
float3 sharcMaterialFactor(float3 albedo) { return max(albedo,.05f)+.02f/21.f; }
#elif DENSE_CACHE == 2
float denseKjSH(float4 sh,float3 n)
{
    if(gKjLinearSH!=0u) return dot(sh,float4(.8862f,1.0233f*n));
    float R0=sh.x; float3 R1=.5f*sh.yzw; float lenR1=length(R1);
    if(!(R0>0.f)) return 0.f;
    if(lenR1<1e-8f) return R0;
    float q=.5f*(1.f+dot(R1/lenR1,n)),ratio=lenR1/R0;
    float p=1.f+2.f*ratio,a=(1.f-ratio)/(1.f+ratio);
    return R0*(a+(1.f-a)*(p+1.f)*pow(max(0.f,q),p));
}
bool denseLookup(float3 p,float3 n,float3 albedo,out float3 value)
{
    value=0.f;
    float3 q=abs((p-gCamera)/.02f);
    uint c=uint(clamp(ceil(max(0.f,log2(max(q.x,max(q.y,q.z))/15.f))),0.f,11.f));
    float diameter=.02f*float(1u<<c);
    int3 local=int3(floor((p+n*diameter*.5f)/diameter))-gKjOrigin[c].xyz;
    uint3 coord=uint3(clamp(local,int3(0),int3(31)));
    uint cell=coord.x+32u*coord.y+1024u*coord.z+32768u*c;
    uint2 meta=gKjGridRead.Load2(cell*8u);
    if((meta.y&1u)==0u || (meta.y&2u)!=0u) return false;
    uint e=meta.x;
    float3 incident=float3(denseKjSH(gKjSHRead[e*3u],n),denseKjSH(gKjSHRead[e*3u+1u],n),denseKjSH(gKjSHRead[e*3u+2u],n));
    incident=max(0.f,incident);
    if(!all(isfinite(incident)) || gKjReadyRead[e]==0u) return false;
    // Native persistent indirect component ONLY. No live B direct/emission.
    value=incident*albedo;
    return true;
}
#endif
#if DENSE_CACHE == 0 || DENSE_CACHE == 1
bool denseLookup(float3 p,float3 n,float3 albedo,out float3 value)
{
    float width;
#if DENSE_CACHE == 0
    uint refined;
    int slot=denseReadWC(p,denseCell(p,width),denseNormalBin(n),value,refined);
#else
    int slot=denseReadSlot(denseCell(p,width),denseNormalBin(n),value);
    value*=sharcMaterialFactor(albedo);
#endif
    return slot>=0;
}
#endif
float2 denseSample(uint i)
{
    // Midpoint Hammersley cosine measure; Cranley-Patterson shift depends ONLY on sequence.
    float2 shift=gSequence==0u?float2(0.f):float2(float(denseHash(gSequence)>>8),float(denseHash(gSequence^0xa511e9b3u)>>8))*(1.f/16777216.f);
    return frac(float2((float(i)+.5f)/float(gSamples),float(reversebits(i))*2.3283064365386963e-10f)+shift);
}
float3 denseDirection(float3 n,float2 u)
{
    float3 t=normalize(cross(abs(n.z)<.999f?float3(0,0,1):float3(0,1,0),n));
    float r=sqrt(u.x),phi=2.f*M_PI*u.y;
    return t*(r*cos(phi))+cross(n,t)*(r*sin(phi))+n*sqrt(1.f-u.x);
}
ShadingData denseSurface(HitInfo hit,float3 incident)
{
    TriangleHit triangle=hit.getTriangleHit();
    return gScene.materials.prepareShadingData(gScene.getVertexData(triangle),gScene.getMaterialID(triangle.instanceID),-incident);
}

#if DENSE_CACHE == 0 || DENSE_CACHE == 1
Texture2D<PackedHitInfo> gSurfaceVBuffer;
cbuffer HashDebugCB { uint2 gDebugPixel; };
RWStructuredBuffer<float4> gDebugRows;

// Single primary hit, exact LOD only. No training, fallback or diagnostic atomics.
[numthreads(1,1,1)]
void hashCacheDebug()
{
    gDebugRows[3] = float4(0.f);
    HitInfo hit = HitInfo(gSurfaceVBuffer[gDebugPixel]);
    if (!hit.isValid()) return;
    float3 direction = gScene.camera.computeRayPinhole(gDebugPixel, gDim, false).dir;
    ShadingData sd = denseSurface(hit, direction);
    if (!sd.frontFacing && !sd.mtl.isDoubleSided()) return;
    float3 normal = sd.getOrientedFaceNormal();
    float width;
    int4 address = denseCell(sd.posW, width);
    float3 factor = float3(1.f);
#if DENSE_CACHE == 1
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    factor = sharcMaterialFactor(material.getProperties(sd).diffuseReflectionAlbedo);
#endif
    gDebugRows[0] = float4(float3(address.xyz), width);
    gDebugRows[1] = float4(normal, float(address.w));
    gDebugRows[2] = float4(factor, float(denseNormalBin(normal)));
    gDebugRows[3] = float4(sd.posW, 1.f);
    for (uint bin = 0; bin < (DENSE_CACHE == 0 ? 6u : 8u); ++bin)
    {
        float3 rgb;
#if DENSE_CACHE == 0
        uint refined;
        int slot = denseReadWC(sd.posW,address,bin,rgb,refined);
#if WC_ADAPTIVE
        if (refined && bin == denseNormalBin(normal))
        {
            float fine = width / float(1u << refined);
            gDebugRows[0] = float4(floor((sd.posW + .0001f) / fine), fine);
            gDebugRows[1].w = float(address.w) - float(refined);
        }
#endif
#else
        int slot = denseReadSlot(address, bin, rgb);
#endif
        gDebugRows[4 + bin] = float4(rgb, float(slot));
    }
}
#endif

#if DENSE_CACHE == 0
bool surfaceLookupWithCoarseFallback(float3 p, float3 n, out float3 value)
{
    // Debug only. Native FG and dense evaluation keep their exact-level policy.
    if (denseLookup(p, n, float3(0.f), value)) return true;
    float3 biased = p + .0001f;
    float3 relative = biased - gCamera;
    uint level = uint(clamp(.5f * log2(max(dot(relative, relative) * gDistanceScaleSq, 1e-30f)), 0.f, 23.f));
    uint3 finest = uint3(gSnappedCell) + uint3(int3(floor((biased - gSnappedCamera) / gMinCell)));
    float3 a = abs(n);
    uint axis = a.x >= a.y && a.x >= a.z ? 0u : (a.y >= a.z ? 1u : 2u);
    uint face = axis * 2u + (n[axis] < 0.f ? 2u : 1u);
    for (uint coarseLevel = level + 1u; coarseLevel <= min(level + 2u, 23u); ++coarseLevel)
    {
        uint3 cell = finest >> coarseLevel;
        uint key = (cell.x & 255u) | ((cell.y & 255u) << 8) | ((cell.z & 255u) << 16) | (coarseLevel << 24) | (face << 29);
        uint index = denseHash(key) >> 12;
        for (uint i = 0u; i < 4u; ++i)
        {
            uint slot = (index + i) & (gSize - 1u);
#if WC_ADAPTIVE
            if (gKeys[slot].x == key && (gKeys[slot].y & kWCChildMask) == 0u)
#else
            if (gKeys[slot] == key)
#endif
            {
                // Key existence is native validity; valid black does not fall back.
                value = gLighting[slot].rgb * 16.f;
                return true;
            }
        }
    }
    value = 0.f;
    return false;
}
[numthreads(8,8,1)]
void surfaceMain(uint3 dispatch : SV_DispatchThreadID)
{
    uint2 pixel = dispatch.xy;
    if (any(pixel >= gDim)) return;
    float3 value = 0.f;
    HitInfo hit = HitInfo(gSurfaceVBuffer[pixel]);
    if (hit.isValid())
    {
        float3 direction = gScene.camera.computeRayPinhole(pixel, gDim, false).dir;
        ShadingData sd = denseSurface(hit, direction);
        if (sd.frontFacing || sd.mtl.isDoubleSided())
            surfaceLookupWithCoarseFallback(sd.posW, sd.getOrientedFaceNormal(), value);
    }
    gOutput[pixel] = float4(value, 1.f);
}
#endif
bool denseValid(ShadingData sd)
{
    return all(isfinite(sd.posW)) && all(isfinite(sd.faceN)) && dot(sd.faceN,sd.faceN)>1e-12f && (sd.frontFacing || sd.mtl.isDoubleSided());
}
bool denseHemisphere(ShadingData sd,BSDFProperties properties,float3 direction)
{
    bool validTangent;
    ShadingFrame sf=ShadingFrame::createSafe(properties.guideNormal,sd.tangentW,validTangent);
    return dot(sd.getOrientedFaceNormal(),direction)>0.f && isValidHemisphereReflection(sd,sf,sf.toLocal(sd.V),sf.toLocal(direction),direction);
}
float3 denseFallback(ShadingData sd,BSDFProperties properties)
{
    float3 value=properties.emission;
#if USE_ANALYTIC_LIGHTS
    // Enumerate every analytic light, without reservoir/light-grid approximation.
    // Point/directional are exact; host rejects area/distant analytic sources.
    for(uint l=0u;l<gScene.getLightCount();++l)
    {
        let light=gScene.getLight(l);
        AnalyticLightSample sample;
        bool ok=false;
        if(light.type==uint(LightType::Point)) ok=samplePointLight(sd.posW,light,sample);
        else if(light.type==uint(LightType::Directional)) ok=sampleDirectionalLight(sd.posW,light,sample);
        else if(light.type==uint(LightType::Distant)) ok=sampleDistantLight(sd.posW,light,float2(.5f),sample);
        else if(light.type==uint(LightType::Rect)) ok=sampleRectAreaLight(sd.posW,light,float2(.5f),sample);
        else if(light.type==uint(LightType::Disc)) ok=sampleDiscAreaLight(sd.posW,light,float2(.5f),sample);
        else if(light.type==uint(LightType::Sphere)) ok=sampleSphereAreaLight(sd.posW,light,float2(.5f),sample);
        if(!ok || !denseHemisphere(sd,properties,sample.dir)) continue;
        float3 origin=computeRayOrigin(sd.posW,dot(sd.faceN,sample.dir)>=0.f?sd.faceN:-sd.faceN);
        SceneRayQuery<1> shadow;
        if(shadow.traceVisibilityRay(Ray(origin,sample.dir,0.f,sample.distance)))
            value+=properties.diffuseReflectionAlbedo*(max(0.f,dot(properties.guideNormal,sample.dir))/M_PI)*sample.Li;
    }
#endif
    return value; // Preserve raw non-finite values for driver validation instead of hiding them.
}
[numthreads(8,8,1)]
void main(uint3 dispatch:SV_DispatchThreadID)
{
    uint2 pixel=dispatch.xy;
    if(any(pixel>=gDim)) return;
    // computeRayPinhole uses pixel centers (no GBuffer remap, jitter or training resolution).
    Ray primary=gScene.camera.computeRayPinhole(pixel,gDim,false);
    SceneRayQuery<1> query; // Alpha-test enabled, matching camera/GBuffer visibility.
    float hitT;
    HitInfo hit=query.traceRay(primary,hitT);
    float3 sum=0.f;
    float3 fallbackSum=0.f;
    uint cacheHits=0u;
    float validPrimary=0.f;
    if(hit.isValid())
    {
        ShadingData a=denseSurface(hit,primary.dir);
        if(denseValid(a))
        {
            validPrimary=1.f;
            let materialA=gScene.materials.getMaterialInstance(a,ExplicitLodTextureSampler(0.f));
            let propertiesA=materialA.getProperties(a);
            for(uint i=0u;i<gSamples;++i)
            {
                float3 direction=denseDirection(propertiesA.guideNormal,denseSample(i));
                if(!denseHemisphere(a,propertiesA,direction)) continue;
                float3 origin=computeRayOrigin(a.posW,dot(a.faceN,direction)>=0.f?a.faceN:-a.faceN);
                HitInfo secondary=query.traceRay(Ray(origin,direction,0.f,FLT_MAX),hitT);
                if(!secondary.isValid()) continue; // Background is deliberately zero, even with environment.
                ShadingData b=denseSurface(secondary,direction);
                if(!denseValid(b)) continue;
                let materialB=gScene.materials.getMaterialInstance(b,ExplicitLodTextureSampler(0.f));
                let propertiesB=materialB.getProperties(b);
                float3 outgoing;
#if DENSE_CACHE == 2
                float3 cacheNormal=propertiesB.guideNormal;
#else
                float3 cacheNormal=b.getOrientedFaceNormal();
#endif
                if(denseLookup(b.posW,cacheNormal,propertiesB.diffuseReflectionAlbedo,outgoing))
                {
                    sum+=outgoing;
                    ++cacheHits;
                }
                else
                {
                    fallbackSum+=denseFallback(b,propertiesB);
                }
            }
            // pdf=cos(theta)/pi cancels Lambert cosine/pi. A albedo exactly once, no A direct.
            sum*=propertiesA.diffuseReflectionAlbedo/float(gSamples);
            fallbackSum*=propertiesA.diffuseReflectionAlbedo/float(gSamples);
        }
    }
    // Preserve raw RGB (including non-finite) so validation fails visibly rather than silently sanitizing.
    gOutput[pixel]=float4(sum,validPrimary);
    gFallbackOutput[pixel]=float4(fallbackSum,validPrimary);
    gCoverage[pixel]=float(cacheHits)/float(gSamples);
}
