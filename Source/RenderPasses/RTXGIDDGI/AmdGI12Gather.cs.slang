// Capsaicin v1.3 / 914b915 gi1.comp InterpolateScreenProbes (1515-1638).
// AMD MIT license reproduced in AmdGI12Shared.slangh. Diffuse-only adapter:
// no near-field AO producer => official HAS_OCCLUSION-disabled path (ao=1).
#include "AmdGI12ScreenProbes.slang"
RWTexture2D<float4> g_AmdGI12NativeIrradiance;
[numthreads(8,8,1)]
void InterpolateScreenProbes(uint2 did:SV_DispatchThreadID)
{
    if(any(did>=g_BufferDimensions)) return;
    float depth=g_DepthBuffer.Load(int3(did,0));
    float3 normal=g_GeometryNormalBuffer.Load(int3(did,0)).xyz;
    g_AmdGI12NativeIrradiance[did]=float4(0,0,0,1);
    if(dot(normal,normal)==0) return;
    normal=normalize(2*normal-1);
    float3 world=ScreenProbes_transformPointProjection((did+0.5f)/g_BufferDimensions,depth,g_ViewProjectionInverse);
    float cell=distance(g_Eye,world)*g_ScreenProbesConstants.cell_size;
    // Native random jitter proposal; PCG replaces Capsaicin's blue-noise texture.
    ScreenProbes_Random rng=ScreenProbes_MakeRandom(did.x+did.y*g_BufferDimensions.x,g_FrameIndex);
    int2 jitter=int2((2*rng.rand2()-1)*g_ScreenProbesConstants.probe_spawn_tile_size);
    uint2 pos=did, candidate=uint2(clamp(int2(did)+jitter,0,int2(g_BufferDimensions)-1));
    float3 candidateWorld=ScreenProbes_transformPointProjection((candidate+0.5f)/g_BufferDimensions,g_DepthBuffer.Load(int3(candidate,0)),g_ViewProjectionInverse);
    if(abs(dot(candidateWorld-world,normal))<0.5f*cell) pos=candidate;
    uint4 probes;
    probes.x=ScreenProbes_FindClosestProbe(pos);
    if(probes.x==kGI1_InvalidId) return;
    uint2 seed=ScreenProbes_UnpackSeed(probes.x);
    int2 offset=int2(pos.x<seed.x?-1:1,pos.y<seed.y?-1:1);
    probes.y=ScreenProbes_FindClosestProbe(pos,int2(offset.x,0));
    probes.z=ScreenProbes_FindClosestProbe(pos,int2(0,offset.y));
    probes.w=ScreenProbes_FindClosestProbe(pos,offset);
    if(probes.y==probes.x) probes.y=kGI1_InvalidId;
    if(probes.z==probes.y||probes.z==probes.x) probes.z=kGI1_InvalidId;
    if(probes.w==probes.z||probes.w==probes.y||probes.w==probes.x) probes.w=kGI1_InvalidId;
    float4 w=0;
    for(uint i=0;i<4;++i) if(probes[i]!=kGI1_InvalidId)
    {
        uint2 probeSeed=ScreenProbes_UnpackSeed(probes[i]);
        float pd=g_DepthBuffer.Load(int3(probeSeed,0));
        float3 pp=ScreenProbes_transformPointProjection((probeSeed+0.5f)/g_BufferDimensions,pd,g_ViewProjectionInverse);
        if(abs(dot(pp-world,normal))<=cell)
        {
            w[i]=saturate(1-abs(ScreenProbes_toLinearDepth(pd,g_NearFar)-ScreenProbes_toLinearDepth(depth,g_NearFar))/ScreenProbes_toLinearDepth(depth,g_NearFar));
            w[i]*=max(dot(normal,normalize(2*g_GeometryNormalBuffer.Load(int3(probeSeed,0)).xyz-1)),0.f);
            w[i]=pow(w[i],8.f);
        }
    }
    bool backup=dot(w,w)==0;
    if(backup) w=float4(1,probes.y!=kGI1_InvalidId?1:0,probes.z!=kGI1_InvalidId?1:0,probes.w!=kGI1_InvalidId?1:0);
    w/=w.x+w.y+w.z+w.w;
    normal=normalize(2*g_ShadingNormalBuffer.Load(int3(did,0)).xyz-1);
    float3 irradiance=0;
    // Unlike reference, skip zero weights to avoid out-of-bounds SH reads for
    // invalid duplicate probes (multiplying an invalid load by zero is unsafe).
    for(uint j=0;j<4;++j) if(w[j]>0)
        irradiance+=w[j]*ScreenProbes_CalculateSHIrradiance_BentCone(normal,1.f,ScreenProbes_UnpackSeed(probes[j])/g_ScreenProbesConstants.probe_size);
    g_AmdGI12NativeIrradiance[did]=float4(max(irradiance,0),backup?0:1);
}
