import Scene.Scene;
cbuffer BuildCB
{
    uint3 gDims;float gCell;
    float3 gLo;uint gTriangleCount;
    uint gInstanceCount;uint gStep;uint gSourceOffset;uint gDestinationOffset;
    uint gSeedSplit;
    uint3 gSourceShape;uint gSourceEdge;
    uint3 gDestinationShape;uint gDestinationEdge;
};
StructuredBuffer<uint4> gInstances; // instance ID, first triangle, triangle count, reserved
RWStructuredBuffer<uint> gOcc;
StructuredBuffer<uint> gSeedIn;
RWStructuredBuffer<uint> gSeedOut;
StructuredBuffer<uint> gSeedIn1;
RWStructuredBuffer<uint> gSeedOut1;
RWTexture3D<float> gField;
RWStructuredBuffer<uint> gTree;
uint index(uint3 p){return (p.z*gDims.y+p.y)*gDims.x+p.x;}
uint readSeed(uint i){return i<gSeedSplit?gSeedIn[i]:gSeedIn1[i-gSeedSplit];}
void writeSeed(uint i,uint value){if(i<gSeedSplit)gSeedOut[i]=value;else gSeedOut1[i-gSeedSplit]=value;}
float3 position(uint i){return float3(i%gDims.x,(i/gDims.x)%gDims.y,i/(gDims.x*gDims.y));}
bool outside(uint3 p){return any(p>=gDims);}
bool occupiedAt(uint3 p){if(outside(p))return false;uint i=index(p);return ((gOcc[i/32]>>(i%32))&1)!=0;}
bool separated(float3 axis,float3 a,float3 b,float3 c)
{
    float aa=dot(axis,a),bb=dot(axis,b),cc=dot(axis,c),r=dot(abs(axis),float3(.50001));
    return min(aa,min(bb,cc))>r || max(aa,max(bb,cc)) < -r;
}
bool overlaps(float3 center,float3 v0,float3 v1,float3 v2)
{
    float3 a=v0-center,b=v1-center,c=v2-center;
    if(any(min(a,min(b,c))>float3(.50001)) || any(max(a,max(b,c))<float3(-.50001)))return false;
    float3 e0=b-a,e1=c-b,e2=a-c;
    if(separated(cross(e0,e1),a,b,c))return false;
    float3 edges[3]={e0,e1,e2};
    for(uint e=0;e<3;e++)
    {
        float3 v=edges[e];
        if(separated(float3(0,-v.z,v.y),a,b,c) || separated(float3(v.z,0,-v.x),a,b,c) || separated(float3(-v.y,v.x,0),a,b,c))return false;
    }
    return true;
}
groupshared float3 vertices[3];
groupshared int3 lower;
groupshared int3 upper;
groupshared uint dominant;
groupshared bool degenerate;
[numthreads(8,8,1)]
void voxelize(uint3 group:SV_GroupID,uint3 lane:SV_GroupThreadID)
{
    uint triangle=group.x+group.y*65535u;
    if(triangle>=gTriangleCount)return;
    if(all(lane==0))
    {
        uint l=0,r=gInstanceCount;
        while(l+1<r){uint m=(l+r)/2;if(gInstances[m].y<=triangle)l=m;else r=m;}
        uint4 desc=gInstances[l];GeometryInstanceID instance=GeometryInstanceID(desc.x);
        uint3 indices=gScene.getIndices(instance,triangle-desc.y);
        float4x4 world=gScene.getWorldMatrix(instance);
        for(uint v=0;v<3;v++)vertices[v]=(mul(world,float4(gScene.getVertex(indices[v]).position,1)).xyz-gLo)/gCell;
        float3 n=abs(cross(vertices[1]-vertices[0],vertices[2]-vertices[0]));
        dominant=n.x>=n.y && n.x>=n.z?0:(n.y>=n.z?1:2);
        degenerate=n[dominant]<1e-12;
        lower=max(int3(ceil(min(vertices[0],min(vertices[1],vertices[2]))-.5)),int3(0));
        upper=min(int3(floor(max(vertices[0],max(vertices[1],vertices[2]))+.5)),int3(gDims)-1);
    }
    GroupMemoryBarrierWithGroupSync();
    if(degenerate)return;
    uint u=dominant==0?1:0,v=dominant==2?1:2;
    float3 a=vertices[0],b=vertices[1],c=vertices[2],n=cross(b-a,c-a);
    for(int y=lower[v]+int(lane.y);y<=upper[v];y+=8)
    for(int x=lower[u]+int(lane.x);x<=upper[u];x+=8)
    {
        float depth=a[dominant]-(n[u]*(float(x)-a[u])+n[v]*(float(y)-a[v]))/n[dominant];
        float radius=.5*(abs(n[u])+abs(n[v]))/abs(n[dominant]);
        int start=int(ceil(depth-radius-.50001)),end=int(floor(depth+radius+.50001));
        for(int z=max(0,start);z<=min(int(gDims[dominant])-1,end);z++)
        {
            int3 p=0;p[u]=x;p[v]=y;p[dominant]=z;
            if(overlaps(float3(p),a,b,c)){uint i=index(uint3(p));InterlockedOr(gOcc[i/32],1u<<(i%32));}
        }
    }
}
[numthreads(4,4,4)]
void initialize(uint3 p:SV_DispatchThreadID)
{if(!outside(p)){uint i=index(p);writeSeed(i,occupiedAt(p)?i:0xffffffffu);}}
[numthreads(4,4,4)]
void jump(uint3 p:SV_DispatchThreadID)
{
    if(outside(p))return;
    uint i=index(p),best=readSeed(i);if(best==i){writeSeed(i,i);return;}
    float distance=1e30;if(best!=0xffffffffu){float3 d=position(best)-float3(p);distance=dot(d,d);}
    for(int z=-1;z<=1;z++)for(int y=-1;y<=1;y++)for(int x=-1;x<=1;x++)
    {
        int3 q=int3(p)+int3(x,y,z)*int(gStep);
        if(any(q<0)||outside(uint3(q)))continue;
        uint seed=readSeed(index(uint3(q)));if(seed==0xffffffffu)continue;
        float3 d=position(seed)-float3(p);float d2=dot(d,d);
        if(d2<distance){best=seed;distance=d2;}
    }
    writeSeed(i,best);
}
[numthreads(4,4,4)]
void store(uint3 p:SV_DispatchThreadID)
{
    if(outside(p))return;
    uint i=index(p),seed=readSeed(i);float value=255;
    if(seed==i)value=0;
    else if(seed!=0xffffffffu)value=floor(clamp(1+length(position(seed)-float3(p)),0,255)+.5);
    gField[p]=value/255.0;
}
[numthreads(256,1,1)]
void reduceBinary(uint3 id:SV_DispatchThreadID)
{
    uint i=id.x+id.y*65535u*256u;if(i>=gDestinationShape.x*gDestinationShape.y*gDestinationShape.z)return;
    uint3 q=uint3(i%gDestinationShape.x,(i/gDestinationShape.x)%gDestinationShape.y,i/(gDestinationShape.x*gDestinationShape.y))*2;
    uint value=0;
    for(uint z=0;z<2;z++)for(uint y=0;y<2;y++)for(uint x=0;x<2;x++)
    {
        uint3 p=q+uint3(x,y,z);if(any(p>=gSourceShape))continue;
        uint child=(p.z*gSourceShape.y+p.y)*gSourceShape.x+p.x;
        value|=gSourceEdge==1?uint(occupiedAt(p)):gTree[gSourceOffset+child];
    }
    gTree[gDestinationOffset+i]=value;
}
[numthreads(256,1,1)]
void packLeaves(uint3 id:SV_DispatchThreadID)
{
    uint i=id.x+id.y*65535u*256u;if(i>=gDestinationShape.x*gDestinationShape.y*gDestinationShape.z)return;
    uint3 q=uint3(i%gDestinationShape.x,(i/gDestinationShape.x)%gDestinationShape.y,i/(gDestinationShape.x*gDestinationShape.y))*4;
    uint2 mask=0;
    for(uint z=0;z<4;z++)for(uint y=0;y<4;y++)for(uint x=0;x<4;x++)
    {uint bit=z*16+y*4+x;mask[bit/32]|=uint(occupiedAt(q+uint3(x,y,z)))<<(bit%32);}
    gTree[i*2]=mask.x;gTree[i*2+1]=mask.y;
}
uint packedChild(uint3 p)
{
    if(any(p>=gSourceShape))return 0;
    uint i=(p.z*gSourceShape.y+p.y)*gSourceShape.x+p.x;
    if(gSourceEdge==4)return gTree[i*2]|gTree[i*2+1];
    return (gTree[gSourceOffset+i/32]>>(i%32))&1;
}
[numthreads(256,1,1)]
void reducePacked(uint3 id:SV_DispatchThreadID)
{
    uint word=id.x+id.y*65535u*256u,count=gDestinationShape.x*gDestinationShape.y*gDestinationShape.z;
    if(word>=(count+31)/32)return;uint bits=0;
    for(uint bit=0;bit<32;bit++)
    {
        uint i=word*32+bit;if(i>=count)break;
        uint3 q=uint3(i%gDestinationShape.x,(i/gDestinationShape.x)%gDestinationShape.y,i/(gDestinationShape.x*gDestinationShape.y))*2;
        uint value=0;
        for(uint z=0;z<2;z++)for(uint y=0;y<2;y++)for(uint x=0;x<2;x++)value|=packedChild(q+uint3(x,y,z));
        if(value!=0)bits|=1u<<bit;
    }
    gTree[gDestinationOffset+word]=bits;
}
