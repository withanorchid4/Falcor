// Slang port of scripts/brixelizer-benchmark/trace.wgsl.
// Adapted from AMD FidelityFX SDK v1.1.4 FfxBrixelizerTraverseRaw.
// Copyright (c) 2024 Advanced Micro Devices, Inc. See LICENSE-AMD.txt.
// Single-volume adapter, not full Brixelizer GI or native AMD field generation.
#define D gDims
#define B ((D+5u)/7u)
#define M ((B+3u)/4u)
#define T ((B+15u)/16u)
#define HI float3(D-1u)
#define AD uint3(BRIXEL_ATLAS_X,BRIXEL_ATLAS_Y,BRIXEL_ATLAS_Z)
#define USE_ATLAS (ALGORITHM==10 || ALGORITHM==12 || ALGORITHM==14)
#define MANUAL_FILTER (ALGORITHM==13 || ALGORITHM==14)
#define LOCAL_LIMIT (ALGORITHM==12?8u:512u)
uint flat(uint3 p,uint3 d) {return p.x+d.x*(p.y+d.y*p.z);}
uint3 unpack3(uint v,uint bits) {return uint3(v,v>>bits,v>>(bits*2u))&uint3((1u<<bits)-1u);}
// Explicit parallel-axis handling avoids 0*inf for axis-aligned test rays.
float2 intersect(float3 o,float3 d,float3 inv,float3 lo,float3 hi) {
    if(any(lo>hi)) {return float2(1e30,-1e30);}
    let parallel=abs(d)<float3(1e-20);
    if(any(parallel&((o<lo)|(o>hi)))) {return float2(1e30,-1e30);}
    let x=(lo-o)*inv;let y=(hi-o)*inv;
    let near=select(min(x,y),float3(-1e30),parallel);
    let far=select(max(x,y),float3(1e30),parallel);
    return float2(max(near.x,max(near.y,near.z)),min(far.x,min(far.y,far.z)));
}
uint3 coord(float3 p,float3 d,float size,uint3 dim) {
    return uint3(clamp(floor((p+sign(d)*0.0001)/size),float3(0),float3(dim-1u)));
}
float exit_t(float3 o,float3 d,float3 inv,uint3 p,float size) {
    let edge=(float3(p)+select(float3(0),float3(1),d>float3(0)))*size;
    let dt=select((edge-o)*inv,float3(1e30),abs(d)<float3(1e-20));
    return min(dt.x,min(dt.y,dt.z));
}
// Slang port of trace_roma.wgsl; same snap/column query semantics.
// Inverse concentric disk -> square; hemisphere uses equal-area disk mapping.
uint choose_snap_view(float3 direction) {
    let d=select(direction,-direction,direction.y<0.0);
    let disk=float2(d.x,d.z)/sqrt(1.0+d.y);
    let radius=length(disk);let phi=atan2(disk.y,disk.x);let quarter=0.7853981633974483;
    var square=float2(0);
    if(radius>0.0) {
        if(abs(phi)<=quarter){square=float2(radius,phi*radius/quarter);}
        else if(phi>quarter && phi<3.0*quarter){square=float2((2.0*quarter-phi)*radius/quarter,radius);}
        else if(abs(phi)>=3.0*quarter){let a=-radius;let angle=phi-select(-4.0*quarter,4.0*quarter,phi>0.0);square=float2(a,angle*a/quarter);}
        else {let b=-radius;square=float2((-2.0*quarter-phi)*b/quarter,b);}
    }
    let bin=uint2(clamp(floor((square+1.0)*0.5*float(4u)),float2(0),float2(float(4u-1u))));
    return bin.y*4u+bin.x;
}
struct SnapBasis {float4 right;float4 up;float4 forward;};
StructuredBuffer<SnapBasis> snapBases;
Texture2D<uint> snapMasks;
bool snap_query(uint id,uint3 bc,float3 entry,float3 original,uint view,float st,float se,out float result,out uint diagnostic){
    diagnostic=0;
    SnapBasis v=snapBases[view];float3 p=entry-float3(bc*7u)-3.5;
    float3 q=float3(dot(p,v.right.xyz)/v.right.w,dot(p,v.up.xyz)/v.up.w,dot(p,v.forward.xyz)/v.forward.w)+3.5;
    float signZ=dot(original,v.forward.xyz)>=0?1.0:-1.0;
    float3 snapped=v.forward.xyz*signZ;
    float3 inv=select(1.0/snapped,float3(1e30),abs(snapped)<float3(1e-20));
    // Both the original-ray hierarchy segment and the actual snap ray must stay inside brick.
    float2 clip=intersect(entry,snapped,inv,float3(bc*7u),float3(bc*7u+7u));
    float span=min(se-st,clip.y);result=st;if(span<0||any(q.xy<0)||any(q.xy>7))return false;
    uint2 xy=uint2(clamp(floor(q.xy),float2(0),float2(6)));
    float dz=signZ/v.forward.w;float zEnd=q.z+dz*span;
    int low=max(0,int(floor(min(q.z,zEnd))));int high=min(6,int(floor(max(q.z,zEnd))));
    if(low>high)return false;
    uint tile=id*16u+view;uint tiles=SNAP_ATLAS_WIDTH/8u;
    uint bits=snapMasks.Load(int3(uint2(tile%tiles,tile/tiles)*8u+xy,0));
    bits&=((127u<<uint(low))& (127u>>uint(6-high)));
    if(bits==0)return false;
    int z=signZ>0?firstbitlow(bits):firstbithigh(bits);
    float delta=max(0.0,((signZ>0?float(z):float(z+1))-q.z)/dz);
    result=st+delta;
#ifdef SNAP_VALIDATE
    float referenceDelta=1e30;
    for(uint k=0;k<7;k++)if((bits&(1u<<k))!=0){float a=(float(k)-q.z)/dz,b=(float(k+1)-q.z)/dz;float near=max(0.0,min(a,b));float far=min(span,max(a,b));if(near<=far)referenceDelta=min(referenceDelta,near);}
    if(abs(referenceDelta-delta)>1e-4)diagnostic|=4u;
    if(result<st||result>se||delta>clip.y)diagnostic|=8u;
#endif
    return delta<=span && result>=st && result<=se;
}
float4 traverse(float3 origin,float3 dir) {
    uint chosen=choose_snap_view(dir);
    let inv=select(1.0/dir,float3(1e30),abs(dir)<float3(1e-20));
    let o=(origin-LO)/CELL;let interval=intersect(o,dir,inv,float3(0),HI);
    var t=max(0.0,interval.x);let end=interval.y;
    var steps=0u;var visits=0u;var hit=0.0;var flags=0u;
    // Budgets are explicit. AMD's 32 outer iterations are unsuitable for a whole scene.
    while(true) {
        if(t>=end||hit>0.0) {break;}
        visits++;if(visits>4096u) {flags|=2u;break;}
        let tc=coord(o+dir*t,dir,112.0,T);
        let te=min(end,exit_t(o,dir,inv,tc,112.0));
        let tb=brixTop[flat(tc,T)];let ti=intersect(o,dir,inv,tb.lo.xyz,tb.hi.xyz);
        if(ti.x>te||ti.y<t||ti.x>ti.y) {t=te+0.0002;continue;}
        t=max(t,ti.x);
        while(true) {
            if(t>=te||hit>0.0) {break;}
            visits++;if(visits>4096u) {flags|=2u;break;}
            let mc=coord(o+dir*t,dir,28.0,M);let me=min(te,exit_t(o,dir,inv,mc,28.0));
            let v=brixMiddle[flat(mc,M)];
            if(v==0xffffffffu) {t=me+0.0002;continue;}
            let ml=float3(mc*28u)+float3(unpack3(v,5u))*(28.0/32.0);
            let mh=float3(mc*28u)+float3(unpack3(v>>15u,5u)+1u)*(28.0/32.0);
            let mi=intersect(o,dir,inv,ml,mh);
            if(mi.x>me||mi.y<t||mi.x>mi.y) {t=me+0.0002;continue;}
            t=max(t,mi.x);
            while(true) {
                if(t>=me||hit>0.0) {break;}
                visits++;if(visits>4096u) {flags|=2u;break;}
                let bc=coord(o+dir*t,dir,7.0,B);let be=min(me,exit_t(o,dir,inv,bc,7.0));
                let b=brixBricks[flat(bc,B)];
                if(b.x!=0xffffffffu) {
                    let bl=float3(bc*7u)+float3(unpack3(b.y,3u));
                    let bh=float3(bc*7u)+float3(unpack3(b.y>>9u,3u));
                    let bi=intersect(o,dir,inv,bl,bh);var st=max(t,bi.x);let se=min(be,bi.y);
                    if(st<=se) {
                        float localHit; uint diagnostic; steps++;
                        if(snap_query(b.x,bc,o+dir*st,dir,chosen,st,se,localHit,diagnostic)){hit=1.0;t=localHit;}
                        flags|=diagnostic;

                    }
                }
                if(hit>0.0||((flags&2u)!=0u)) {break;}
                t=be+0.0002;
            }
            if((flags&2u)!=0u) {break;}
            if(hit==0.0) {t=me+0.0002;}
        }
        if((flags&2u)!=0u) {break;}
        if(hit==0.0) {t=te+0.0002;}
    }
    return float4(t*CELL,float(steps),hit,float(flags));
}
