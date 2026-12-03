// Kajiya 9fdec0f inc/hash.hlsl and quasi_random.hlsl adaptations.
// Copyright (c) 2019 Embark Studios; MIT notice in KajiyaRTDGI.slang.
uint krtHash1(uint x) { x+=(x<<10u); x^=x>>6u; x+=x<<3u; x^=x>>11u; x+=x<<15u; return x; }
uint krtHashCombine(uint x,uint y)
{ uint s=(x*1664525u+y+1013904223u)*1664525u; s^=s>>11u; s^=(s<<7u)&0x9d2c5680u; s^=(s<<15u)&0xefc60000u; s^=s>>18u; return s; }
uint krtHash2(uint2 p) { return krtHashCombine(p.x,krtHash1(p.y)); }
uint krtHash3(uint3 p) { return krtHashCombine(p.x,krtHash2(p.yz)); }
float krtU01(uint p) { return asfloat((p&0x007fffffu)|0x3f800000u)-1.f; }
float krtRandom(inout uint state) { uint r=state; state=krtHash1(state); return krtU01(r); }
float krtIGN(uint2 p) { return frac(52.9829189f*frac(.06711056f*float(p.x)+.00583715f*float(p.y))); }
float2 krtR2(uint n) { return frac(float(n)*float2(.75487766624669276f,.56984029099805326f)+.5f); }
Texture2D<float4> gKrtBlueNoise;
float4 krtBlueNoise(uint2 p,uint frame)
{ uint2 offset=uint2(krtR2(frame)*256.f); return gKrtBlueNoise[(p+offset)%256u]*(255.f/256.f)+(.5f/256.f); }
float3x3 krtBasis(float3 n)
{
    float3 b1,b2;
    if(n.z<0.f) { float a=1.f/(1.f-n.z),b=n.x*n.y*a;
        b1=float3(1.f-n.x*n.x*a,-b,n.x); b2=float3(b,n.y*n.y*a-1.f,-n.y); }
    else { float a=1.f/(1.f+n.z),b=-n.x*n.y*a;
        b1=float3(1.f-n.x*n.x*a,b,-n.x); b2=float3(b,1.f-n.y*n.y*a,-n.y); }
    // Rows here pair with the row-vector mul at the Falcor call site.
    return float3x3(b1,b2,n);
}
