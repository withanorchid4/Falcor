// Once Human FastHDDA flow adapted to the shared Godot-style block masks.
// Source: OrangeeZ/godot-pineapple da1410fa hddagi_integrate.glsl (trace_ray_hdda).
// Keep a 64-cell coarse skip for the full scene, without camera cascades.
@group(0) @binding(3) var<storage,read> packed:array<u32>;
const B4X:u32=$B4Xu;const B4Y:u32=$B4Yu;
const B8X:u32=$B8Xu;const B8Y:u32=$B8Yu;
const B16X:u32=$B16Xu;const B16Y:u32=$B16Yu;
const B32X:u32=$B32Xu;const B32Y:u32=$B32Yu;
const FULL_BINARY:bool=$FULL_BINARY;
const R16_OFFSET:u32=$R16_OFFSETu;const R32_OFFSET:u32=$R32_OFFSETu;
const B64X:u32=$B64Xu;const B64Y:u32=$B64Yu;
const R8_OFFSET:u32=$R8_OFFSETu;const R64_OFFSET:u32=$R64_OFFSETu;
// DDA axis stepping follows Falcor's SDFSBS.slang; traversal is over the full
// occupancy grid and hits voxel boxes rather than solving an SDF inside a voxel.
// Algorithm: Amanatides & Woo, 1987. Simultaneous tied-axis stepping follows Falcor.
@group(0) @binding(1) var<storage,read_write> output:array<vec4<f32>>;
struct TestRay { origin:vec4<f32>, direction:vec4<f32> }
@group(0) @binding(2) var<storage,read> test_rays:array<TestRay>;
const NX:u32=$NXu; const NY:u32=$NYu; const NZ:u32=$NZu;
const WIDTH:u32=$WIDTHu; const HEIGHT:u32=$HEIGHTu;
const RAY_COUNT:u32=$RAY_COUNTu;
const BITSET:bool=$BITSET;
const CELL:f32=$CELL;
const LO:vec3<f32>=vec3<f32>($LO);
// The shared voxelizer defines integer coordinates as voxel centers.
const BOX_MIN:vec3<f32>=LO-0.5*CELL;
const BOX_MAX:vec3<f32>=LO+(vec3<f32>(f32(NX),f32(NY),f32(NZ))-0.5)*CELL;
const MAX_VISITS:u32=NX+NY+NZ+3u;
fn traverse(origin:vec3<f32>,dir:vec3<f32>)->vec4<f32> {
    var t=0.0;var end=1e30;
    for(var a=0u;a<3u;a++) {
        // Explicit +/- zero handling avoids 0*infinity at slab boundaries.
        if(dir[a]==0.0) {
            if(origin[a]<BOX_MIN[a] || origin[a]>=BOX_MAX[a]) {return vec4<f32>(0);}
        } else {
            let aa=(BOX_MIN[a]-origin[a])/dir[a];
            let bb=(BOX_MAX[a]-origin[a])/dir[a];
            t=max(t,min(aa,bb));end=min(end,max(aa,bb));
        }
    }
    if(t>=end) {return vec4<f32>(0);}
    let grid_origin=(origin-LO)/CELL+0.5;
    let q=grid_origin+(dir/CELL)*t;
    var voxel=vec3<i32>(floor(q));
    var signs=vec3<i32>(0);var next=vec3<f32>(1e30);var delta=vec3<f32>(0);
    for(var a=0u;a<3u;a++) {
        // At an exact boundary select the cell entered by the ray.
        if(dir[a]<0.0 && q[a]==floor(q[a])) {voxel[a]-=1;}
        voxel[a]=clamp(voxel[a],0,vec3<i32>(i32(NX),i32(NY),i32(NZ))[a]-1);
        if(dir[a]>0.0) {
            signs[a]=1;delta[a]=CELL/dir[a];
            next[a]=(f32(voxel[a]+1)-grid_origin[a])*delta[a];
        } else if(dir[a]<0.0) {
            signs[a]=-1;delta[a]=-CELL/dir[a];
            next[a]=(grid_origin[a]-f32(voxel[a]))*delta[a];
        }
    }
    let inverse=vec3<f32>(signs)*delta;
    // Once Human GDC 2025, slides 123/128: unified StepFastHDDA, no PrepareDDA.
    // Keep the current packed layout and 64/8/4/1 sizes to isolate traversal.
    var level=3u;
    var exit0=end;var exit1=end;var exit2=end;
    var cached_mask=vec2<u32>(0);
    var visits=0u;var hit=0.0;
    while(all(voxel>=vec3<i32>(0)) && all(voxel<vec3<i32>(i32(NX),i32(NY),i32(NZ))) && t<end && visits<MAX_VISITS*8u) {
        visits++;
        let shift=(0x6320u>>(level*4u))&15u;
        let size=1i<<shift;
        let block=(voxel>>vec3<u32>(shift))<<vec3<u32>(shift);
        let v=vec3<u32>(voxel)>>vec3<u32>(shift);
        var has_occupancy=false;
        if(level==0u) {
            let local=vec3<u32>(voxel)&vec3<u32>(3u);
            let bit=local.z*16u+local.y*4u+local.x;
            has_occupancy=((select(cached_mask.x,cached_mask.y,bit>=32u)>>(bit&31u))&1u)!=0u;
        } else if(level==1u) {
            let i=((v.z*B4Y+v.y)*B4X+v.x)*2u;
            cached_mask=vec2<u32>(packed[i],packed[i+1u]);
            has_occupancy=(cached_mask.x|cached_mask.y)!=0u;
        } else {
            var i=(v.z*B8Y+v.y)*B8X+v.x;var offset=R8_OFFSET;
            if(level==3u) {i=(v.z*B64Y+v.y)*B64X+v.x;offset=R64_OFFSET;}
            has_occupancy=((packed[offset+i/32u]>>(i%32u))&1u)!=0u;
        }
        if(has_occupancy && level==0u) {hit=1.0;break;}
        // All hierarchy levels share the same boundary calculation and advance.
        let boundary=block+select(vec3<i32>(0),vec3<i32>(size),dir>vec3<f32>(0));
        let crossing=select((vec3<f32>(boundary)-grid_origin)*inverse,vec3<f32>(1e30),dir==vec3<f32>(0));
        let closest=min(crossing.x,min(crossing.y,crossing.z));
        let position=grid_origin+(dir/CELL)*closest;
        var entered=clamp(vec3<i32>(floor(position)),block,block+size-1);
        let crossed=crossing<=vec3<f32>(closest);
        entered=select(entered,block+select(vec3<i32>(-1),vec3<i32>(size),dir>vec3<f32>(0)),crossed);
        // Preserve the existing exact-boundary control instead of slide epsilon.
        let lower=(vec3<f32>(entered)-grid_origin)*inverse;
        let upper=(vec3<f32>(entered+1)-grid_origin)*inverse;
        let positive=dir>vec3<f32>(0);
        let decrease=select(lower<=vec3<f32>(closest),lower>vec3<f32>(closest),positive);
        let increase=select(upper>vec3<f32>(closest),upper<=vec3<f32>(closest),positive);
        let correct=(!crossed)&(dir!=vec3<f32>(0));
        entered+=select(vec3<i32>(0),vec3<i32>(1),correct&increase)-select(vec3<i32>(0),vec3<i32>(1),correct&decrease);
        entered=select(clamp(entered,block,block+size-1),entered,crossed);
        // Occupied: descend without moving. Empty: advance on the same path.
        level-=select(0u,1u,has_occupancy);
        exit0=select(exit0,closest,has_occupancy && level==0u);
        exit1=select(exit1,closest,has_occupancy && level==1u);
        exit2=select(exit2,closest,has_occupancy && level==2u);
        voxel=select(entered,voxel,has_occupancy);
        t=select(max(t,closest),t,has_occupancy);
        // Returning to a parent only changes the level; no DDA re-initialization.
        // Bounded ascent expressed as selects; avoid a variable-index local array.
        level+=select(0u,1u,level==0u && t>=exit0);
        level+=select(0u,1u,level==1u && t>=exit1);
        level+=select(0u,1u,level==2u && t>=exit2);
    }
    let exhausted=visits>=MAX_VISITS*8u && hit==0.0 && t<end;
    return vec4<f32>(t,f32(visits),hit,select(0.0,2.0,exhausted));
}
@compute @workgroup_size(8,8)
fn main(@builtin(global_invocation_id) id:vec3<u32>) {
    if(id.x>=WIDTH || id.y>=HEIGHT) {return;}
    let origin=vec3<f32>(-9.0,1.6,0.0);
    let forward=normalize(vec3<f32>(17.0,0.9,0.0));
    let right=normalize(cross(forward,vec3<f32>(0,1,0)));let up=cross(right,forward);
    let uv=(vec2<f32>(id.xy)+0.5)/vec2<f32>(f32(WIDTH),f32(HEIGHT))*2.0-1.0;
    let dir=normalize(forward+right*uv.x*(f32(WIDTH)/f32(HEIGHT))*(12.0/18.0)-up*uv.y*(12.0/18.0));
    output[id.y*WIDTH+id.x]=traverse(origin,dir);
}
@compute @workgroup_size(64)
fn test_main(@builtin(global_invocation_id) id:vec3<u32>) {
    if(id.x>=RAY_COUNT) {return;}
    output[id.x]=traverse(test_rays[id.x].origin.xyz,test_rays[id.x].direction.xyz);
}
