// Shared grid conventions match scripts/sdf-benchmark: integer voxel centers.
cbuffer GridCB
{
    uint3 gDims; float gCell;
    float3 gLo; uint gLevelCount;
    uint2 gFrameDim; uint gRomaAngular; uint gRomaSplit;
    uint4 gLevelInfo[6];
    uint4 gPackedOffsets;
};
StructuredBuffer<uint> occupied;
StructuredBuffer<uint> hierarchy;
StructuredBuffer<uint> packed;
Texture3D<float> field;
SamplerState field_sampler;
StructuredBuffer<uint> atlas0;
StructuredBuffer<uint> atlas1;
StructuredBuffer<uint> atlas2;
struct View { float4 right; float4 up; float4 forward; float4 lo; uint4 shape; };
StructuredBuffer<View> views;
#define NX (gDims.x)
#define NY (gDims.y)
#define NZ (gDims.z)
#define WIDTH (gFrameDim.x)
#define HEIGHT (gFrameDim.y)
#define CELL gCell
#define LO gLo
#define DIMS gDims
#define BOX_MIN (LO-0.5*CELL)
#define BOX_MAX (LO+(float3(gDims)-0.5)*CELL)
#define MAX_VISITS (NX+NY+NZ+3u)
#define LEVELS gLevelCount
#define LEVEL_INFO gLevelInfo
#define BITSET true
#define ABSOLUTE_TIMES (ALGORITHM==9)
#define FULL_BINARY PACKED_FULL_LEVELS
#define B4X ((NX+3u)/4u)
#define B4Y ((NY+3u)/4u)
#define B8X ((NX+7u)/8u)
#define B8Y ((NY+7u)/8u)
#define B16X ((NX+15u)/16u)
#define B16Y ((NY+15u)/16u)
#define B32X ((NX+31u)/32u)
#define B32Y ((NY+31u)/32u)
#define B64X ((NX+63u)/64u)
#define B64Y ((NY+63u)/64u)
#define R8_OFFSET gPackedOffsets.x
#define R16_OFFSET gPackedOffsets.y
#define R32_OFFSET gPackedOffsets.z
#define R64_OFFSET gPackedOffsets.w
#define ANGULAR gRomaAngular
#define SPLIT gRomaSplit
#define CENTER (LO+(float3(gDims)-1.0)*0.5*CELL)
#define SNAP (ALGORITHM==6)
#define ANY_HIT ROMA_ANY_HIT
#define TMIN 0.0
#define TMAX 1e30
// Preserve WGSL select's argument order and component-wise vector semantics.
float select(float a,float b,bool c){return c?b:a;}
int select(int a,int b,bool c){return c?b:a;}
uint select(uint a,uint b,bool c){return c?b:a;}
float2 select(float2 a,float2 b,bool c){return c?b:a;}
float3 select(float3 a,float3 b,bool c){return c?b:a;}
int2 select(int2 a,int2 b,bool c){return c?b:a;}
int3 select(int3 a,int3 b,bool c){return c?b:a;}
uint2 select(uint2 a,uint2 b,bool c){return c?b:a;}
uint3 select(uint3 a,uint3 b,bool c){return c?b:a;}
float2 select(float2 a,float2 b,bool2 c){return float2(c.x?b.x:a.x,c.y?b.y:a.y);}
float3 select(float3 a,float3 b,bool3 c){return float3(c.x?b.x:a.x,c.y?b.y:a.y,c.z?b.z:a.z);}
int2 select(int2 a,int2 b,bool2 c){return int2(c.x?b.x:a.x,c.y?b.y:a.y);}
int3 select(int3 a,int3 b,bool3 c){return int3(c.x?b.x:a.x,c.y?b.y:a.y,c.z?b.z:a.z);}
uint2 select(uint2 a,uint2 b,bool2 c){return uint2(c.x?b.x:a.x,c.y?b.y:a.y);}
uint3 select(uint3 a,uint3 b,bool3 c){return uint3(c.x?b.x:a.x,c.y?b.y:a.y,c.z?b.z:a.z);}
uint read_word(uint i){if(i<SPLIT)return atlas0[i];if(i<2u*SPLIT)return atlas1[i-SPLIT];return atlas2[i-2u*SPLIT];}

struct BrixBounds {float4 lo;float4 hi;};
StructuredBuffer<uint2> brixBricks;
StructuredBuffer<uint> brixMiddle;
StructuredBuffer<BrixBounds> brixTop;
