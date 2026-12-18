// Adapted from UE 5.9 Engine/Shaders/Private/Lumen/LumenScreenProbe*.usf/.ush.
// Copyright Epic Games, Inc. All Rights Reserved. Unreal Engine licensed source.
// Falcor triangle/material/resource bridge and fixed-depth comparison seam.
// See docs/LumenScreenProbeGather.md for source mapping and deliberate exclusions.
struct LspProbe
{
    float3 position; float depth;
    float3 normal; uint valid;
    uint2 pixel; uint2 padding;
};
Texture2D<float4> gLspBlueNoise;
RWTexture2D<float4> gLspShortAO,gLspAOFull;
RWTexture2D<float> gLspAODepth;
float2 lspNoise(uint2 p, uint frame)
{
    return gLspBlueNoise.Load(int3(p.x & 127u, (p.y & 127u) + (frame & 63u)*128u, 0)).xy;
}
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
// UE LumenScreenSpaceBentNormal.usf horizon search, two slices / three
// steps per side. Falcor supplies positive linear depth in place of UE HZB.
uint2 lspAOPixel(uint2 p)
{
    uint phase=lspAOFrame()&3u;
    return min(p*2u+uint2(phase&1u,phase>>1u),gFrameDim-1u);
}
[numthreads(8,8,1)]
void lspAODepth(uint3 id:SV_DispatchThreadID)
{
    uint2 halfDim=(gFrameDim+1u)/2u;
    if(any(id.xy>=halfDim)) return;
    float depth=0.f;
    // Furthest depth at HZB mip zero; background must remain unoccluded.
    for(uint k=0;k<4u;++k)
    {
        ShadingData sd;
        if(!lspSurface(min(id.xy*2u+uint2(k&1u,k>>1u),gFrameDim-1u),sd))
        { depth=0.f; break; }
        depth=max(depth,abs(mul(gScene.camera.data.viewMat,float4(sd.posW,1.f)).z));
    }
    gLspAODepth[id.xy]=depth;
}
float3 lspAOViewPosition(float2 uv,float depth)
{
    float2 cs=(uv-.5f)*float2(2.f,-2.f);
    return float3((cs.x+gScene.camera.data.projMat[0][2])*depth/gScene.camera.data.projMat[0][0],
        (cs.y+gScene.camera.data.projMat[1][2])*depth/gScene.camera.data.projMat[1][1],depth);
}
[numthreads(8,8,1)]
void lspShortAO(uint3 id:SV_DispatchThreadID)
{
    uint2 pixel=id.xy,halfDim=(gFrameDim+1u)/2u;
    if(any(pixel>=halfDim)) return;
    LspProbe p=lspLoadProbe(lspAOPixel(pixel));
    if(!p.valid) { gLspShortAO[pixel]=float4(0.f,0.f,0.f,1.f); return; }
    float2 uv=(float2(p.pixel)+.5f)/float2(gFrameDim);
    float3 center=lspAOViewPosition(uv,p.depth),v=-normalize(center);
    float3 n=mul(gScene.camera.data.viewMat,float4(p.normal,0.f)).xyz;
    n.z=-n.z;
    float2 random=lspNoise(pixel,lspAOFrame());
    float visibility=0.f,correction=0.f; float3 bent=0.f;
    for(uint slice=0;slice<2u;++slice)
    {
        float phi=(float(slice)+random.x)*(.5f*M_PI);
        float3 direction=float3(cos(phi),sin(phi),0.f);
        float3 orthogonal=direction-dot(direction,v)*v;
        float3 axis=normalize(cross(direction,v));
        float3 projected=n-axis*dot(n,axis);
        float projectedLength=length(projected);
        if(projectedLength<1e-6f) continue;
        float signNorm=sign(dot(orthogonal,projected));
        float cn=saturate(dot(projected,v)/projectedLength);
        float angle=signNorm*acos(cn),sn=signNorm*sqrt(max(0.f,1.f-cn*cn));
        correction+=projectedLength*(angle*sn+cn);
        float2 low=float2(-sn,sn),horizon=low;
        for(uint step=0;step<3u;++step)
        {
            float fraction=(float(step)+random.y)/3.f;
            float2 radius=(fraction*fraction*32.f+1.f)/float2(gFrameDim);
            for(uint side=0;side<2u;++side)
            {
                float2 sampleUV=uv+radius*direction.xy*float2(1.f,-1.f)*(side==0u?1.f:-1.f);
                if(any(sampleUV<=0.f)||any(sampleUV>=1.f)) continue;
                uint2 q=min(uint2(sampleUV*float2(halfDim)),halfDim-1u);
                float depth=gLspAODepth[q];
                if(depth<=0.f) continue;
                float3 delta=lspAOViewPosition(sampleUV,depth)-center;
                float distance=length(delta);
                if(distance<1e-6f) continue;
                float h=dot(delta,v)/distance;
                h=lerp(h,low[side],saturate(abs(delta.z)/(p.depth*.3f)));
                horizon[side]=max(horizon[side],h);
            }
        }
        float h0=-acos(clamp(horizon.y,-1.f,1.f)),h1=acos(clamp(horizon.x,-1.f,1.f));
        visibility+=projectedLength*(2.f*cn+2.f*(h0+h1)*sn-cos(2.f*h0-angle)-cos(2.f*h1-angle))*.25f;
        float t0=(6.f*sin(h0-angle)-sin(3.f*h0-angle)+6.f*sin(h1-angle)-sin(3.f*h1-angle)
            +16.f*sn-3.f*(sin(h0+angle)+sin(h1+angle)))/12.f;
        float t1=(-cos(3.f*h0-angle)-cos(3.f*h1-angle)+8.f*cn
            -3.f*(cos(h0+angle)+cos(h1+angle)))/12.f;
        // Rodrigues rotation from (0,0,-1) to ViewVector, as in UE.
        float3 local=float3(direction.xy*t0,-t1);
        float3 rotationAxis=cross(float3(0,0,-1),v);
        float3 rotated=local+cross(rotationAxis,local)
            +cross(rotationAxis,cross(rotationAxis,local))/max(1.f-v.z,1e-5f);
        bent+=rotated*projectedLength;
    }
    float ao=correction>1e-6f?clamp(visibility/correction,.03f,1.f):1.f;
    bent.z=-bent.z;
    bent=mul(transpose((float3x3)gScene.camera.data.viewMat),bent);
    gLspShortAO[pixel]=float4(length(bent)>1e-5f?normalize(bent):p.normal,ao);
}
float4 lspReadAO(uint2 pixel,LspProbe p)
{
    uint2 halfDim=(gFrameDim+1u)/2u;
    float2 coord=(float2(pixel)-float2(lspAOFrame()&1u,(lspAOFrame()>>1u)&1u))*.5f;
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

// Clamp each component independently before reprojection blending. RTDGI only consumes visibility.
float4 lspBlendAO(uint2 pixel, float4 history, float4 current, float alpha)
{
    float4 mean=0.f,second=0.f;
    float samples=0.f;
    for(int y=-1;y<=1;++y) for(int x=-1;x<=1;++x)
    {
        uint2 q=uint2(clamp(int2(pixel)+int2(x,y),int2(0),int2(gFrameDim)-1));
        if(!HitInfo(gVBuffer[q]).isValid()) continue;
        float4 sample=gLspAOFull[q];mean+=sample;second+=sample*sample;samples+=1.f;
    }
    mean/=max(samples,1.f);
    float4 extent=sqrt(max(second/max(samples,1.f)-mean*mean,0.f));
    return lerp(clamp(history,mean-extent,mean+extent),current,alpha);
}
