// Independent adapter: existing R8 field -> Brixelizer-style sparse bricks/AABB tree.
const D:vec3<u32>=vec3<u32>($NXu,$NYu,$NZu);
const B:vec3<u32>=(D+5u)/7u;
const M:vec3<u32>=(B+3u)/4u;
const T:vec3<u32>=(B+15u)/16u;
const A:vec3<u32>=vec3<u32>($AXu,$AYu,$AZu);
struct Bounds { lo:vec4<f32>, hi:vec4<f32> }
@group(0) @binding(0) var field:texture_3d<f32>;
@group(0) @binding(1) var<storage,read_write> bricks:array<vec2<u32>>;
@group(0) @binding(2) var<storage,read_write> counter:atomic<u32>;
@group(0) @binding(3) var<storage,read_write> middle:array<u32>;
@group(0) @binding(4) var<storage,read_write> top:array<Bounds>;
@group(0) @binding(5) var<storage,read_write> atlas_words:array<u32>;
var<workgroup> bmin:array<atomic<u32>,3>;
var<workgroup> bmax:array<atomic<u32>,3>;
fn flat(p:vec3<u32>,d:vec3<u32>)->u32 {return p.x+d.x*(p.y+d.y*p.z);}
fn unpack3(v:u32,bits:u32)->vec3<u32> {let mask=(1u<<bits)-1u;return vec3<u32>(v,v>>bits,v>>(bits*2u))&vec3<u32>(mask);}
fn pack3(p:vec3<u32>,bits:u32)->u32 {return p.x|(p.y<<bits)|(p.z<<(bits*2u));}
@compute @workgroup_size(4,4,4)
fn classify(@builtin(workgroup_id) brick:vec3<u32>,@builtin(local_invocation_id) lid:vec3<u32>,@builtin(local_invocation_index) lane:u32) {
    if(lane<3u) {atomicStore(&bmin[lane],8u);atomicStore(&bmax[lane],0u);}
    workgroupBarrier();
    for(var z=0u;z<2u;z++) {for(var y=0u;y<2u;y++) {for(var x=0u;x<2u;x++) {
        let q=lid+vec3<u32>(x,y,z)*4u;
        let p=min(brick*7u+q,D-1u);
        // d = R8*255-1. Only samples with d <= 0 can support d < .05.
        if(textureLoad(field,vec3<i32>(p),0).r*255.0<1.5) {
            for(var axis=0u;axis<3u;axis++) {
                atomicMin(&bmin[axis],q[axis]);atomicMax(&bmax[axis],q[axis]);
            }
        }
    }}}
    workgroupBarrier();
    if(lane==0u) {
        let i=flat(brick,B);
        if(atomicLoad(&bmin[0])==8u) {bricks[i]=vec2<u32>(0xffffffffu,0u);return;}
        var lo=vec3<u32>(atomicLoad(&bmin[0]),atomicLoad(&bmin[1]),atomicLoad(&bmin[2]));
        var hi=vec3<u32>(atomicLoad(&bmax[0]),atomicLoad(&bmax[1]),atomicLoad(&bmax[2]));
        // Include the complete trilinear support of every candidate sample.
        lo=vec3<u32>(max(vec3<i32>(lo)-1,vec3<i32>(0)));
        hi=min(hi+1u,vec3<u32>(7u));
        bricks[i]=vec2<u32>(atomicAdd(&counter,1u),pack3(lo,3u)|(pack3(hi,3u)<<9u));
    }
}
@compute @workgroup_size(4,4,4)
fn build_middle(@builtin(global_invocation_id) p:vec3<u32>) {
    if(any(p>=M)) {return;}
    var lo=vec3<u32>(0xffffffffu);var hi=vec3<u32>(0u);
    for(var z=0u;z<4u;z++) {for(var y=0u;y<4u;y++) {for(var x=0u;x<4u;x++) {
        let c=p*4u+vec3<u32>(x,y,z);if(any(c>=B)) {continue;}
        let b=bricks[flat(c,B)];if(b.x==0xffffffffu) {continue;}
        let q=c*7u-p*28u;
        lo=min(lo,q+unpack3(b.y,3u));hi=max(hi,q+unpack3(b.y>>9u,3u));
    }}}
    let i=flat(p,M);middle[i]=0xffffffffu;
    if(lo.x!=0xffffffffu) {
        // AMD's bottom AABB: 5 bits per axis, 32 subdivisions of four bricks.
        let qlo=lo*32u/28u;let qhi=min((hi*32u+27u)/28u-1u,vec3<u32>(31u));
        middle[i]=pack3(qlo,5u)|(pack3(qhi,5u)<<15u);
    }
}
@compute @workgroup_size(4,4,4)
fn build_top(@builtin(global_invocation_id) p:vec3<u32>) {
    if(any(p>=T)) {return;}
    var lo=vec3<f32>(1e30);var hi=vec3<f32>(-1e30);
    for(var z=0u;z<4u;z++) {for(var y=0u;y<4u;y++) {for(var x=0u;x<4u;x++) {
        let c=p*4u+vec3<u32>(x,y,z);if(any(c>=M)) {continue;}
        let v=middle[flat(c,M)];if(v==0xffffffffu) {continue;}
        let q=vec3<f32>(c*28u);
        lo=min(lo,q+vec3<f32>(unpack3(v,5u))*(28.0/32.0));
        hi=max(hi,q+vec3<f32>(unpack3(v>>15u,5u)+1u)*(28.0/32.0));
    }}}
    top[flat(p,T)]=Bounds(vec4<f32>(lo,0),vec4<f32>(hi,0));
}
@compute @workgroup_size(4,4,4)
fn fill_atlas(@builtin(workgroup_id) brick:vec3<u32>,@builtin(local_invocation_index) lane:u32) {
    let b=bricks[flat(brick,B)];if(b.x==0xffffffffu) {return;}
    let tile=vec3<u32>(b.x%A.x,(b.x/A.x)%A.y,b.x/(A.x*A.y))*8u;
    // Each thread writes two packed R8 words (four consecutive x texels each).
    for(var k=0u;k<2u;k++) {
        let w=lane+k*64u;let q=vec3<u32>((w%2u)*4u,(w/2u)%8u,w/16u);
        var word=0u;
        for(var x=0u;x<4u;x++) {
            let p=min(brick*7u+q+vec3<u32>(x,0,0),D-1u);
            let byte=u32(round(textureLoad(field,vec3<i32>(p),0).r*255.0));
            word|=byte<<(x*8u);
        }
        let a=tile+q;atlas_words[(a.x/4u)+(A.x*2u)*(a.y+(A.y*8u)*a.z)]=word;
    }
}
