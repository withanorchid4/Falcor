RWStructuredBuffer<uint4> output;
cbuffer Input { uint seed; uint stochastic; }
uint hash1(uint x) { x+=x<<10; x^=x>>6; x+=x<<3; x^=x>>11; x+=x<<15;return x; }
uint hash1_mut(inout uint x) {uint y=x; x=hash1(x);return y;}
float u01(uint h) {return asfloat((h&0x007fffffu)|0x3f800000u)-1.f;}
[numthreads(1,1,1)] void main()
{
    uint rng=seed;
    float3 jitter=select(false,float3(u01(hash1_mut(rng)),u01(hash1_mut(rng)),u01(hash1_mut(rng)))-.5,0.f.xxx);
    output[0]=uint4(rng,asuint(jitter));
    uint reference=hash1(hash1(hash1(seed)));
    output[1]=uint4(reference,rng==reference,rng==seed,0);
    uint dynamicRng=seed;
    float3 dynamicJitter=select(stochastic!=0,float3(u01(hash1_mut(dynamicRng)),u01(hash1_mut(dynamicRng)),u01(hash1_mut(dynamicRng)))-.5,0.f.xxx);
    output[2]=uint4(dynamicRng,asuint(dynamicJitter));
}
