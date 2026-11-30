// WorldCache-only low angular frequency radiance. Not a cosine irradiance convolution.
Texture2D<float4> gSource;
SamplerState gSampler;
RWTexture2DArray<float4> gCube;
float3 cubeDirection(uint face,float2 uv)
{
    if(face==0u) return normalize(float3(1.f,-uv.y,-uv.x));
    if(face==1u) return normalize(float3(-1.f,-uv.y,uv.x));
    if(face==2u) return normalize(float3(uv.x,1.f,uv.y));
    if(face==3u) return normalize(float3(uv.x,-1.f,-uv.y));
    if(face==4u) return normalize(float3(uv.x,-uv.y,1.f));
    return normalize(float3(-uv.x,-uv.y,-1.f));
}
[numthreads(4,4,1)]
void main(uint3 id:SV_DispatchThreadID)
{
    if(any(id.xy>=6u) || id.z>=6u) return;
    float3 sum=float3(0.f);float weightSum=0.f;
    for(uint y=0;y<32u;++y) for(uint x=0;x<32u;++x)
    {
        float2 uv=(float2(id.xy)+(float2(x,y)+.5f)/32.f)/6.f*2.f-1.f;
        float3 d=cubeDirection(id.z,uv);
        float2 latlong=float2(atan2(d.x,-d.z)*.1591549430918953f+.5f,acos(clamp(d.y,-1.f,1.f))*.3183098861837907f);
        float weight=pow(1.f+dot(uv,uv),-1.5f);
        uint sourceWidth,sourceHeight,levels;
        gSource.GetDimensions(0,sourceWidth,sourceHeight,levels);
        // Prefilter the source footprint before quadrature; tiny HDR features
        // must contribute through source mip averages instead of point hits only.
        float angularStep=2.f/(6.f*32.f);
        float sinTheta=max(sqrt(max(0.f,1.f-d.y*d.y)),.01f);
        float footprint=max(float(sourceWidth)*angularStep/(6.28318530718f*sinTheta),float(sourceHeight)*angularStep/3.14159265359f);
        float lod=clamp(log2(max(footprint,1.f)),0.f,float(levels-1u));
        sum+=gSource.SampleLevel(gSampler,latlong,lod).rgb*weight;weightSum+=weight;
    }
    gCube[id]=float4(sum/weightSum,1.f);
}
