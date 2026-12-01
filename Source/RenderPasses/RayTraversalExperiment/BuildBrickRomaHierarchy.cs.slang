// ROMA Snap16 16/4/1 hierarchy, extracted from the retired adapter.
// Bounds quantization and dispatch semantics are unchanged. See LICENSE-AMD.txt.
cbuffer BrickRomaHierarchyCB { uint3 gDims; };
#define D gDims
#define B ((D+5u)/7u)
#define M ((B+3u)/4u)
#define T ((B+15u)/16u)
struct Bounds {float4 lo;float4 hi;};
RWStructuredBuffer<uint2> bricks;
RWStructuredBuffer<uint> middle;
RWStructuredBuffer<Bounds> top;
uint flat(uint3 p,uint3 d) {return p.x+d.x*(p.y+d.y*p.z);}
uint3 unpack3(uint v,uint bits) {let mask=(1u<<bits)-1u;return uint3(v,v>>bits,v>>(bits*2u))&uint3(mask);}
uint pack3(uint3 p,uint bits) {return p.x|(p.y<<bits)|(p.z<<(bits*2u));}
[numthreads(4,4,4)]
void build_middle(uint3 p:SV_DispatchThreadID) {
    if(any(p>=M)) {return;}
    var lo=uint3(0xffffffffu);var hi=uint3(0u);
    for(var z=0u;z<4u;z++) {for(var y=0u;y<4u;y++) {for(var x=0u;x<4u;x++) {
        let c=p*4u+uint3(x,y,z);if(any(c>=B)) {continue;}
        let b=bricks[flat(c,B)];if(b.x==0xffffffffu) {continue;}
        let q=c*7u-p*28u;
        lo=min(lo,q+unpack3(b.y,3u));hi=max(hi,q+unpack3(b.y>>9u,3u));
    }}}
    let i=flat(p,M);middle[i]=0xffffffffu;
    if(lo.x!=0xffffffffu) {
        // AMD's bottom AABB: 5 bits per axis, 32 subdivisions of four bricks.
        let qlo=lo*32u/28u;let qhi=min((hi*32u+27u)/28u-1u,uint3(31u));
        middle[i]=pack3(qlo,5u)|(pack3(qhi,5u)<<15u);
    }
}
[numthreads(4,4,4)]
void build_top(uint3 p:SV_DispatchThreadID) {
    if(any(p>=T)) {return;}
    var lo=float3(1e30);var hi=float3(-1e30);
    for(var z=0u;z<4u;z++) {for(var y=0u;y<4u;y++) {for(var x=0u;x<4u;x++) {
        let c=p*4u+uint3(x,y,z);if(any(c>=M)) {continue;}
        let v=middle[flat(c,M)];if(v==0xffffffffu) {continue;}
        let q=float3(c*28u);
        lo=min(lo,q+float3(unpack3(v,5u))*(28.0/32.0));
        hi=max(hi,q+float3(unpack3(v>>15u,5u)+1u)*(28.0/32.0));
    }}}
    Bounds result;result.lo=float4(lo,0);result.hi=float4(hi,0);top[flat(p,T)]=result;
}
