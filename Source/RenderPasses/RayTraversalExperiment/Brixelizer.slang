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
float distance_cells(float3 p,float3 sample_offset) {
    if(MANUAL_FILTER) {
        // Validation only: both representations use identical global-grid weights.
        let g=clamp(p,float3(0),HI);let q=int3(floor(g));let f=frac(g);
        var base=q;var high=min(q+1,int3(D)-1);
        if(USE_ATLAS) {
            let offset=int3(round(sample_offset-0.5));base+=offset;high+=offset;
        }
        let a=lerp(field.Load(int4(base,0)),field.Load(int4(int3(high.x,base.y,base.z),0)),f.x);
        let b=lerp(field.Load(int4(int3(base.x,high.y,base.z),0)),field.Load(int4(int3(high.x,high.y,base.z),0)),f.x);
        let c=lerp(field.Load(int4(int3(base.x,base.y,high.z),0)),field.Load(int4(int3(high.x,base.y,high.z),0)),f.x);
        let d=lerp(field.Load(int4(int3(base.x,high.y,high.z),0)),field.Load(int4(high,0)),f.x);
        return lerp(lerp(a,b,f.y),lerp(c,d,f.y),f.z)*255.0-1.0;
    }
    var uvw=(p+0.5)/float3(D);
    if(USE_ATLAS) {
        uvw=(p+sample_offset)/float3(AD);
    }
    return field.SampleLevel(field_sampler,uvw,0.0)*255.0-1.0;
}
float4 traverse(float3 origin,float3 dir) {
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
                        let ad=AD/8u;
                        let tile=uint3(b.x%ad.x,(b.x/ad.x)%ad.y,b.x/(ad.x*ad.y));
                        let sample_offset=float3(tile*8u)+0.5-float3(bc*7u);
                        var local_steps=0u;
                        while(true) {
                            if(st>se) {break;}
                            if(steps>=512u) {flags|=2u;break;}
                            if(local_steps>=LOCAL_LIMIT) {flags|=1u;break;}
                            let d=distance_cells(o+dir*st,sample_offset);steps++;local_steps++;
                            if(d<0.05) {hit=1.0;t=st;break;}
                            st+=d;
                        }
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
