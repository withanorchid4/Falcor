struct View {float4 right;float4 up;float4 forward;float4 lo;uint4 shape;};
StructuredBuffer<View> views;
StructuredBuffer<uint> occupied;
RWStructuredBuffer<uint> atlas0;
RWStructuredBuffer<uint> atlas1;
RWStructuredBuffer<uint> atlas2;
cbuffer RomaCB {uint3 gDims;uint gSplit;};
void writeWord(uint i,uint value){if(i<gSplit)atlas0[i]=value;else if(i<2*gSplit)atlas1[i-gSplit]=value;else atlas2[i-2*gSplit]=value;}
uint baseValue(int3 p)
{
    if(any(p<0)||any(p>=int3(gDims)))return 0;
    uint i=(p.z*gDims.y+p.y)*gDims.x+p.x;return (occupied[i/32]>>(i%32))&1;
}
[numthreads(256,1,1)]
void main(uint3 id:SV_DispatchThreadID)
{
    View v=views[id.z];uint3 shape=v.shape.xyz;uint depthWords=(shape.z+31)/32;
    uint i=id.x+id.y*65535u*256u;if(i>=shape.x*shape.y*depthWords)return;
    uint column=i/depthWords,wz=i%depthWords;uint2 xy=uint2(column%shape.x,column/shape.x);
    uint bits=0;
    for(uint b=0;b<32;b++)
    {
        uint z=wz*32+b;if(z>=shape.z)break;
        float3 scale=float3(v.right.w,v.up.w,v.forward.w);
        float3 p=v.lo.xyz+(float3(xy,z)+.5)*scale;
        float3 source=v.right.xyz*p.x+v.up.xyz*p.y+v.forward.xyz*p.z+float3(gDims)*.5;
        if(baseValue(int3(floor(source)))!=0)bits|=1u<<b;
    }
    writeWord(v.shape.w+i,bits);
}
