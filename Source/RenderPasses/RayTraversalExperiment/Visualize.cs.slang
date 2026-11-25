Texture2D<float4> gResult;
RWTexture2D<float4> gColor;
cbuffer DisplayCB {uint2 gFrameDim;uint gDisplay;float gDepthScale;};
[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID)
{
    if(any(id.xy>=gFrameDim))return;
    float4 r=gResult[id.xy];
    if((uint(r.w)&2)!=0){gColor[id.xy]=float4(1,0,0,1);return;}
    if(gDisplay==1){float v=1-exp(-r.y/32);gColor[id.xy]=float4(v,v*v,1-v,1);return;}
    if(r.z==0){gColor[id.xy]=float4(.1,.02,.1,1);return;}
    float v=1-exp(-max(0,r.x)/gDepthScale);gColor[id.xy]=float4(v,v,v,1);
}
