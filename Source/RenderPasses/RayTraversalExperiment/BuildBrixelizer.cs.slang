// GPU construction of the existing Brixelizer-style single-volume adapter.
// See Brixelizer.slang and LICENSE-AMD.txt for provenance and scope.
cbuffer BrixBuildCB {uint3 gDims;uint _pad;uint3 gAtlasTiles;};
#define D gDims
#define B ((D+5u)/7u)
#define M ((B+3u)/4u)
#define T ((B+15u)/16u)
#define A gAtlasTiles
struct Bounds {float4 lo;float4 hi;};
Texture3D<float> field;
RWStructuredBuffer<uint2> bricks;
RWStructuredBuffer<uint> counter;
RWStructuredBuffer<uint> middle;
RWStructuredBuffer<Bounds> top;
RWTexture3D<float> atlas;
groupshared uint bmin[3];
groupshared uint bmax[3];
uint flat(uint3 p,uint3 d) {return p.x+d.x*(p.y+d.y*p.z);}
uint3 unpack3(uint v,uint bits) {let mask=(1u<<bits)-1u;return uint3(v,v>>bits,v>>(bits*2u))&uint3(mask);}
uint pack3(uint3 p,uint bits) {return p.x|(p.y<<bits)|(p.z<<(bits*2u));}
[numthreads(4,4,4)]
void classify(uint3 brick:SV_GroupID,uint3 lid:SV_GroupThreadID,uint lane:SV_GroupIndex) {
    if(lane<3u) {bmin[lane]=8u;bmax[lane]=0u;}
    GroupMemoryBarrierWithGroupSync();
    for(var z=0u;z<2u;z++) {for(var y=0u;y<2u;y++) {for(var x=0u;x<2u;x++) {
        let q=lid+uint3(x,y,z)*4u;
        let p=min(brick*7u+q,D-1u);
        // d = R8*255-1. Only samples with d <= 0 can support d < .05.
        if(field.Load(int4(p,0))*255.0<1.5) {
            for(var axis=0u;axis<3u;axis++) {
                InterlockedMin(bmin[axis],q[axis]);InterlockedMax(bmax[axis],q[axis]);
            }
        }
    }}}
    GroupMemoryBarrierWithGroupSync();
    if(lane==0u) {
        let i=flat(brick,B);
        if(bmin[0]==8u) {bricks[i]=uint2(0xffffffffu,0u);return;}
        var lo=uint3(bmin[0],bmin[1],bmin[2]);
        var hi=uint3(bmax[0],bmax[1],bmax[2]);
        // Include the complete trilinear support of every candidate sample.
        lo=uint3(max(int3(lo)-1,int3(0)));
        hi=min(hi+1u,uint3(7u));
        uint id;InterlockedAdd(counter[0],1u,id);
        bricks[i]=uint2(id,pack3(lo,3u)|(pack3(hi,3u)<<9u));
    }
}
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
[numthreads(4,4,4)]
void fill_atlas(uint3 brick:SV_GroupID,uint3 lid:SV_GroupThreadID) {
    let b=bricks[flat(brick,B)];if(b.x==0xffffffffu)return;
    let tile=uint3(b.x%A.x,(b.x/A.x)%A.y,b.x/(A.x*A.y))*8u;
    for(uint z=0;z<2;z++)for(uint y=0;y<2;y++)for(uint x=0;x<2;x++) {
        uint3 q=lid+uint3(x,y,z)*4u;
        uint3 p=min(brick*7u+q,D-1u);
        atlas[tile+q]=field.Load(int4(p,0));
    }
}

// Validation only; not included in sparse-construction or trace timestamps.
uint hashValue(uint v){v^=v>>16;v*=0x7feb352du;v^=v>>15;v*=0x846ca68bu;return v^(v>>16);}
[numthreads(256,1,1)]
void verify_atlas(uint3 id:SV_DispatchThreadID) {
    if(id.x>=8192)return;
    uint count=B.x*B.y*B.z;
    uint i=hashValue(id.x+20261125u)%count;
    for(uint n=0;n<count;n++) {
        uint2 b=bricks[i];
        if(b.x!=0xffffffffu) {
            uint3 bc=uint3(i%B.x,(i/B.x)%B.y,i/(B.x*B.y));
            uint3 tile=uint3(b.x%A.x,(b.x/A.x)%A.y,b.x/(A.x*A.y))*8u;
            uint bits=hashValue(id.x+97u);uint3 q=uint3(bits,bits>>3,bits>>6)&7u;
            uint3 source=min(bc*7u+q,D-1u);
            uint expected=uint(round(field.Load(int4(source,0))*255));
            uint actual=uint(round(atlas[tile+q]*255));
            if(expected!=actual)InterlockedAdd(counter[0],1u);
            InterlockedAdd(counter[1],1u);return;
        }
        i=(i+1u)%count;
    }
}
