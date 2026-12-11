// Shared primary direct/emission/background history, outside both FG algorithms.
// Static FP32 progressive mean; bounded reprojection when the surface/camera moves.
#if FG_SHARED_PRIMARY
cbuffer ComparisonDirectCB
{
    bool gDirectValid,gDirectStationary;
    float4x4 gDirectPreviousViewProj,gDirectPreviousView;
};
Texture2D<float4> gDirectHistory,gDirectGeometry;
Texture2D<uint2> gDirectSignature;
RWTexture2D<uint2> gDirectSignatureOut;
RWTexture2D<float4> gDirectHistoryOut,gDirectGeometryOut;
[numthreads(8,8,1)]
void fgComparisonDirect(uint3 id:SV_DispatchThreadID)
{
    uint2 pixel=id.xy;if(any(pixel>=gFrameDim)) return;
    HitInfo hit=HitInfo(gVBuffer[pixel]);
    float3 position=0.f,previous=0.f,normal=float3(0,0,1);
    uint2 signature=0u;
    if(hit.isValid())
    {
        ShadingData sd=loadTriangleSurface(hit,primaryRayDirection(pixel));
        position=sd.posW;previous=gScene.getPrevPosW(hit); normal=sd.getOrientedFaceNormal();
        uint3 n=uint3(saturate(normal*.5f+.5f)*1023.f+.5f);
        signature=uint2(hit.getTriangleHit().instanceID.index+1u,n.x|(n.y<<10u)|(n.z<<20u));
    }
    float3 value=gOutputColor[pixel].rgb;
    float frames=1.f;
    if(gDirectValid && hit.isValid())
    {
        bool stationary=gDirectStationary && all(abs(previous-position)<1e-6f);
        float4 clip=mul(gDirectPreviousViewProj,float4(previous,1.f));
        float2 uv=clip.xy/clip.w*float2(.5f,-.5f)+.5f;
        if(stationary) uv=(float2(pixel)+.5f)/float2(gFrameDim);
        if(clip.w>0.f && all(uv>=0.f) && all(uv<1.f))
        {
            float2 coord=uv*float2(gFrameDim)-.5f,f=stationary?float2(0.f):frac(coord);
            int2 base=stationary?int2(pixel):int2(floor(coord));
            float predicted=abs(mul(gDirectPreviousView,float4(previous,1.f)).z);
            float3 history=0.f;float count=0.f,total=0.f;
            for(uint c=0;c<4;++c)
            {
                int2 q=base+int2(c&1u,c>>1u);
                if(any(q<0)||any(q>=int2(gFrameDim))) continue;
                uint2 key=gDirectSignature[q];
                if(key.x!=signature.x) continue;
                float3 oldNormal=float3(key.y&1023u,(key.y>>10u)&1023u,(key.y>>20u)&1023u)/1023.f*2.f-1.f;
                if(dot(normal,oldNormal)<.9f) continue;
                float4 geometry=gDirectGeometry[q];
                float depth=abs(mul(gDirectPreviousView,float4(geometry.xyz,1.f)).z);
                if(geometry.w==0.f || abs(depth-predicted)>max(predicted*.01f,1e-5f)) continue;
                float w=((c&1u)?f.x:1.f-f.x)*((c&2u)?f.y:1.f-f.y);
                float4 h=gDirectHistory[q];history+=h.rgb*w;count+=h.w*w;total+=w;
            }
            if(total>1e-5f)
            {
                frames=stationary?count/total+1.f:min(count/total+1.f,16.f);
                value=lerp(history/total,value,1.f/frames);
            }
        }
    }
    gDirectHistoryOut[pixel]=float4(value,frames);
    gDirectSignatureOut[pixel]=signature;
    gDirectGeometryOut[pixel]=float4(position,hit.isValid()?1.f:0.f);
    gOutputColor[pixel]=float4(finiteRadiance(value,3u),1.f);
}
#endif
