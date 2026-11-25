// Adapted from AMD FidelityFX SDK v1.1.4 FfxBrixelizerTraverseRaw.
// See LICENSE-AMD.txt. Single-volume 16/4/1 AABB traversal and local SDF marching.
@group(0) @binding(0) var field:texture_3d<f32>;
@group(0) @binding(1) var<storage,read_write> output:array<vec4<f32>>;
@group(0) @binding(2) var field_sampler:sampler;
@group(0) @binding(3) var<storage,read> bricks:array<vec2<u32>>;
@group(0) @binding(4) var<storage,read> middle:array<u32>;
struct Bounds {lo:vec4<f32>,hi:vec4<f32>}
@group(0) @binding(5) var<storage,read> top:array<Bounds>;
@group(0) @binding(6) var<storage,read> rays:array<vec4<f32>>;
const D:vec3<u32>=vec3<u32>($NXu,$NYu,$NZu);
const B:vec3<u32>=(D+5u)/7u;const M:vec3<u32>=(B+3u)/4u;const T:vec3<u32>=(B+15u)/16u;
const WIDTH:u32=$WIDTHu;const HEIGHT:u32=$HEIGHTu;
const CELL:f32=$CELL;const LO:vec3<f32>=vec3<f32>($LO);
const HI:vec3<f32>=vec3<f32>(D-1u);
const LOCAL_LIMIT:u32=$LOCAL_LIMITu;
const USE_ATLAS:bool=$USE_ATLAS;const RAY_COUNT:u32=$RAY_COUNTu;
const MANUAL_FILTER:bool=$MANUAL_FILTER;
const AD:vec3<u32>=vec3<u32>($ATLAS_Xu,$ATLAS_Yu,$ATLAS_Zu);
fn flat(p:vec3<u32>,d:vec3<u32>)->u32 {return p.x+d.x*(p.y+d.y*p.z);}
fn unpack3(v:u32,bits:u32)->vec3<u32> {return vec3<u32>(v,v>>bits,v>>(bits*2u))&vec3<u32>((1u<<bits)-1u);}
// Explicit parallel-axis handling avoids 0*inf for axis-aligned test rays.
fn intersect(o:vec3<f32>,d:vec3<f32>,inv:vec3<f32>,lo:vec3<f32>,hi:vec3<f32>)->vec2<f32> {
    if(any(lo>hi)) {return vec2<f32>(1e30,-1e30);}
    let parallel=abs(d)<vec3<f32>(1e-20);
    if(any(parallel&((o<lo)|(o>hi)))) {return vec2<f32>(1e30,-1e30);}
    let x=(lo-o)*inv;let y=(hi-o)*inv;
    let near=select(min(x,y),vec3<f32>(-1e30),parallel);
    let far=select(max(x,y),vec3<f32>(1e30),parallel);
    return vec2<f32>(max(near.x,max(near.y,near.z)),min(far.x,min(far.y,far.z)));
}
fn coord(p:vec3<f32>,d:vec3<f32>,size:f32,dim:vec3<u32>)->vec3<u32> {
    return vec3<u32>(clamp(floor((p+sign(d)*0.0001)/size),vec3<f32>(0),vec3<f32>(dim-1u)));
}
fn exit_t(o:vec3<f32>,d:vec3<f32>,inv:vec3<f32>,p:vec3<u32>,size:f32)->f32 {
    let edge=(vec3<f32>(p)+select(vec3<f32>(0),vec3<f32>(1),d>vec3<f32>(0)))*size;
    let dt=select((edge-o)*inv,vec3<f32>(1e30),abs(d)<vec3<f32>(1e-20));
    return min(dt.x,min(dt.y,dt.z));
}
fn distance_cells(p:vec3<f32>,sample_offset:vec3<f32>)->f32 {
    if(MANUAL_FILTER) {
        // Validation only: both representations use identical global-grid weights.
        let g=clamp(p,vec3<f32>(0),HI);let q=vec3<i32>(floor(g));let f=fract(g);
        var base=q;var high=min(q+1,vec3<i32>(D)-1);
        if(USE_ATLAS) {
            let offset=vec3<i32>(round(sample_offset-0.5));base+=offset;high+=offset;
        }
        let a=mix(textureLoad(field,base,0).r,textureLoad(field,vec3<i32>(high.x,base.y,base.z),0).r,f.x);
        let b=mix(textureLoad(field,vec3<i32>(base.x,high.y,base.z),0).r,textureLoad(field,vec3<i32>(high.x,high.y,base.z),0).r,f.x);
        let c=mix(textureLoad(field,vec3<i32>(base.x,base.y,high.z),0).r,textureLoad(field,vec3<i32>(high.x,base.y,high.z),0).r,f.x);
        let d=mix(textureLoad(field,vec3<i32>(base.x,high.y,high.z),0).r,textureLoad(field,high,0).r,f.x);
        return mix(mix(a,b,f.y),mix(c,d,f.y),f.z)*255.0-1.0;
    }
    var uvw=(p+0.5)/vec3<f32>(D);
    if(USE_ATLAS) {
        uvw=(p+sample_offset)/vec3<f32>(AD);
    }
    return textureSampleLevel(field,field_sampler,uvw,0.0).r*255.0-1.0;
}
@compute @workgroup_size(8,8)
fn main(@builtin(global_invocation_id) id:vec3<u32>) {
    if(id.x>=WIDTH||id.y>=HEIGHT) {return;}
    let pixel=id.y*WIDTH+id.x;
    var origin=vec3<f32>(-9.0,1.6,0.0);
    let forward=normalize(vec3<f32>(17.0,0.9,0.0));
    let right=normalize(cross(forward,vec3<f32>(0,1,0)));let up=cross(right,forward);
    let uv=(vec2<f32>(id.xy)+0.5)/vec2<f32>(f32(WIDTH),f32(HEIGHT))*2.0-1.0;
    var dir=normalize(forward+right*uv.x*(f32(WIDTH)/f32(HEIGHT))*(12.0/18.0)-up*uv.y*(12.0/18.0));
    if(RAY_COUNT>0u) {if(pixel>=RAY_COUNT) {return;}origin=rays[pixel*2u].xyz;dir=rays[pixel*2u+1u].xyz;}
    let inv=select(1.0/dir,vec3<f32>(1e30),abs(dir)<vec3<f32>(1e-20));
    let o=(origin-LO)/CELL;let interval=intersect(o,dir,inv,vec3<f32>(0),HI);
    var t=max(0.0,interval.x);let end=interval.y;
    var steps=0u;var visits=0u;var hit=0.0;var flags=0u;
    // Budgets are explicit. AMD's 32 outer iterations are unsuitable for a whole scene.
    loop {
        if(t>=end||hit>0.0) {break;}
        visits++;if(visits>4096u) {flags|=2u;break;}
        let tc=coord(o+dir*t,dir,112.0,T);
        let te=min(end,exit_t(o,dir,inv,tc,112.0));
        let tb=top[flat(tc,T)];let ti=intersect(o,dir,inv,tb.lo.xyz,tb.hi.xyz);
        if(ti.x>te||ti.y<t||ti.x>ti.y) {t=te+0.0002;continue;}
        t=max(t,ti.x);
        loop {
            if(t>=te||hit>0.0) {break;}
            visits++;if(visits>4096u) {flags|=2u;break;}
            let mc=coord(o+dir*t,dir,28.0,M);let me=min(te,exit_t(o,dir,inv,mc,28.0));
            let v=middle[flat(mc,M)];
            if(v==0xffffffffu) {t=me+0.0002;continue;}
            let ml=vec3<f32>(mc*28u)+vec3<f32>(unpack3(v,5u))*(28.0/32.0);
            let mh=vec3<f32>(mc*28u)+vec3<f32>(unpack3(v>>15u,5u)+1u)*(28.0/32.0);
            let mi=intersect(o,dir,inv,ml,mh);
            if(mi.x>me||mi.y<t||mi.x>mi.y) {t=me+0.0002;continue;}
            t=max(t,mi.x);
            loop {
                if(t>=me||hit>0.0) {break;}
                visits++;if(visits>4096u) {flags|=2u;break;}
                let bc=coord(o+dir*t,dir,7.0,B);let be=min(me,exit_t(o,dir,inv,bc,7.0));
                let b=bricks[flat(bc,B)];
                if(b.x!=0xffffffffu) {
                    let bl=vec3<f32>(bc*7u)+vec3<f32>(unpack3(b.y,3u));
                    let bh=vec3<f32>(bc*7u)+vec3<f32>(unpack3(b.y>>9u,3u));
                    let bi=intersect(o,dir,inv,bl,bh);var st=max(t,bi.x);let se=min(be,bi.y);
                    if(st<=se) {
                        let ad=AD/8u;
                        let tile=vec3<u32>(b.x%ad.x,(b.x/ad.x)%ad.y,b.x/(ad.x*ad.y));
                        let sample_offset=vec3<f32>(tile*8u)+0.5-vec3<f32>(bc*7u);
                        var local_steps=0u;
                        loop {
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
    output[pixel]=vec4<f32>(t*CELL,f32(steps),hit,f32(flags));
}
