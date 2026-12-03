// Adapted from Kajiya 9fdec0f inc/pack_unpack.hlsl, inc/reservoir.hlsl,
// rtdgi/rtdgi_common.hlsl. Copyright (c) 2019 Embark Studios. MIT license;
// full permission and warranty notice is retained in KajiyaRTDGI.slang.
uint krtPackHalf2(float2 v) { return f32tof16(v.x) | (f32tof16(v.y) << 16u); }
float2 krtUnpackHalf2(uint v) { return float2(f16tof32(v & 65535u), f16tof32(v >> 16u)); }
uint krtPackNormal(float3 n)
{
    uint3 p = uint3(saturate(n*.5f+.5f)*float3(2047.f,1023.f,2047.f)+.5f);
    return p.x | (p.y<<11u) | (p.z<<21u);
}
float3 krtUnpackNormal(uint p)
{ return normalize(float3(p&2047u,(p>>11u)&1023u,p>>21u)/float3(2047.f,1023.f,2047.f)*2.f-1.f); }
uint krtPackColor(float3 color)
{ uint3 p=uint3(saturate(sqrt(max(0.f,color)))*255.f+.5f); return p.x|(p.y<<8u)|(p.z<<16u); }
float3 krtUnpackColor(uint p)
{ float3 v=float3(p&255u,(p>>8u)&255u,(p>>16u)&255u)/255.f; return v*v; }
uint krtPackRGB9E5(float3 rgb)
{
    rgb=clamp(rgb,0.f,65408.f);
    float m=max(rgb.x,max(rgb.y,rgb.z));
    int floorExponent=int((asuint(m)&0x7f800000u)>>23u)-127;
    int exponent=max(-16,floorExponent)+1+15;
    float denominator=exp2(float(exponent-15-9));
    int maxMantissa=int(floor(m/denominator+.5f));
    if(maxMantissa==512) { denominator*=2.f; exponent+=1; }
    uint3 mantissa=uint3(floor(rgb/denominator+.5f));
    return (mantissa.x<<23u)|(mantissa.y<<14u)|(mantissa.z<<5u)|uint(exponent);
}
float3 krtUnpackRGB9E5(uint p)
{ return float3((p>>23u)&511u,(p>>14u)&511u,(p>>5u)&511u)*exp2(float(int(p&31u)-24)); }
uint2 krtPayloadPixel(uint p) { return uint2(p&65535u,p>>16u); }
uint krtPayload(uint2 p) { return p.x | (p.y<<16u); }
uint2 krtRaw(KrtSample r) { return uint2(krtPayload(uint2(r.spare.xy)),krtPackHalf2(float2(r.originM.w,max(0.f,r.normalW.w)))); }
float3 krtPositionFromDepth(uint2 p,float inverseDepth)
{
    float3 ray=primaryRayDirection(p);
    float viewZ=mul(gScene.camera.data.viewMat,float4(ray,0.f)).z;
    return gScene.camera.getPosition()+ray*(rcp(inverseDepth)/(-viewZ));
}
void krtReceiver(inout KrtSample r, uint2 c)
{
    if(!krtInside(int2(c),gKrtHalfDim)) return;
    float depth=gKrtHalfDepth[c];
    if(depth!=0.f)
    { r.surface=float4(krtPositionFromDepth(krtPixel(c),depth),rcp(depth)); r.primary=float4(krtWorldNormal(gKrtHalfNormal[c].xyz),1.f); }
}
KrtSample krtLoadHistory(int2 c)
{
    KrtSample r={}; if(!krtInside(c,gKrtHalfDim)) return r;
    uint2 raw=gKrtReservoirHistory[c]; uint2 source=krtPayloadPixel(raw.x);
    if(!krtInside(int2(source),gKrtHalfDim)) return r;
    float2 mw=krtUnpackHalf2(raw.y);
    r.originM=float4(gKrtOriginHistory[source].xyz,mw.x);
    float4 ray=gKrtRayHistory[source]; r.hit=float4(r.originM.xyz+ray.xyz,1.f);
    r.radiance=gKrtRadianceHistory[source];
    float4 normal=gKrtHitNormalHistory[source]; r.normalW=float4(normal.xyz*2.f-1.f,mw.y);
    r.meta=gKrtCandidateMetaHistory[source];
    // Native stores distance from the previous receiver, and the previous receiver's dot.
    r.spare=float4(source,ray.w,normal.w);
    r.primary.w=any(raw!=0u)?1.f:0.f;
    return r;
}
float3 krtBiasedDepthPosition(float3 surface)
{
    float depth=krtDepth(surface),nearZ=gScene.camera.data.nearZ;
    float biasedDepth=min(1.f,(nearZ/depth)*asfloat(0x3f800040u));
    return gScene.camera.getPosition()+(surface-gScene.camera.getPosition())*((nearZ/biasedDepth)/depth);
}
KrtSample krtLoadCandidate(uint2 c)
{
    KrtSample r={}; krtReceiver(r,c);
    r.radiance=gKrtCandidateRadiance[c];
    r.originM=float4(krtCandidateOrigin(krtPixel(c),r.surface.xyz,r.primary.xyz),1.f);
    r.hit=float4(r.originM.xyz+gKrtCandidateHit[c].xyz,1.f);
    r.normalW=float4(krtWorldNormal(gKrtCandidateNormal[c].xyz),1.f);
    r.meta.y=sqrt(length(gKrtCandidateHit[c].xyz)); r.spare.xy=float2(c);
    return r;
}
KrtSample krtLoadSpatial(int2 c, bool resolved)
{
    KrtSample r={}; if(!krtInside(c,gKrtHalfDim)) return r;
    uint2 raw=resolved?gKrtReservoirResolved[c]:gKrtReservoirInput[c];
    if(raw.x==0u) return r; // Native reserves zero payload in spatial reuse.
    uint2 source=krtPayloadPixel(raw.x); if(!krtInside(int2(source),gKrtHalfDim)) return r;
    uint4 packed=gKrtPackedTemporal[source];
    float4 offset=float4(krtUnpackHalf2(packed.y),krtUnpackHalf2(packed.z));
    KrtSample src={}; krtReceiver(src,source); krtReceiver(r,uint2(c));
    src.surface.xyz=krtPositionFromDepth(krtPixel(source),asfloat(packed.x));
    r.hit=float4(src.surface.xyz+offset.xyz,1.f);
    r.radiance=gKrtRadianceOut[source];
    // Spatial target uses half-packed luminance; resolve still fetches the source
    // radiance texture, not a rescaled FP32 materialization.
    if(!resolved) r.radiance.xyz=float3(offset.w);
    float2 mw=krtUnpackHalf2(raw.y); r.originM=float4(src.surface.xyz,mw.x);
    r.normalW=float4(krtUnpackNormal(packed.w),mw.y); r.spare.xy=float2(source);
    if(resolved) r.primary.xyz=krtWorldNormal(gKrtHalfNormal[source].xyz);
    return r;
}
void krtStoreTemporal(uint2 c,KrtSample r)
{
    float3 receiverOrigin=krtCandidateOrigin(krtPixel(c),r.surface.xyz,r.primary.xyz);
    float3 direction=normalize(r.hit.xyz-receiverOrigin);
    gKrtRadianceOut[c]=float4(r.radiance.xyz,dot(r.primary.xyz,direction));
    gKrtOriginOut[c]=float4(r.originM.xyz,0.f);
    gKrtRayOut[c]=float4(r.hit.xyz-r.originM.xyz,length(r.hit.xyz-receiverOrigin));
    gKrtHitNormalOut[c]=float4(r.normalW.xyz*.5f+.5f,-dot(r.normalW.xyz,direction));
    r.spare.xy=float2(c); gKrtReservoirOut[c]=krtRaw(r);
    // Native temporal uses biased-depth receiver here, but spatial reconstructs
    // the source from unbiased depth; preserve that original offset quirk.
    float3 offset=r.hit.xyz-krtBiasedDepthPosition(r.surface.xyz);
    gKrtPackedTemporal[c]=uint4(asuint(rcp(r.surface.w)),krtPackHalf2(offset.xy),
        krtPackHalf2(float2(offset.z,krtLum(r.radiance.xyz))),krtPackNormal(r.normalW.xyz));
}
