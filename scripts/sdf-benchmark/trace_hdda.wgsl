// WGSL adaptation of NanoVDB's aligned variable-dimension HDDA traversal.
// Reference: https://github.com/AcademySoftwareFoundation/openvdb/blob/master/nanovdb/nanovdb/math/HDDA.h
// Dense OR occupancy hierarchy replaces the VDB accessor/tree; not a full NanoVDB port.
@group(0) @binding(3) var<storage,read> hierarchy:array<u32>;
const LEVELS:u32=$LEVELS;
const LEVEL_INFO:array<vec4<u32>,$LEVELS>=array<vec4<u32>,$LEVELS>($LEVEL_INFO);
// DDA axis stepping follows Falcor's SDFSBS.slang; traversal is over the full
// occupancy grid and hits voxel boxes rather than solving an SDF inside a voxel.
// Algorithm: Amanatides & Woo, 1987. Simultaneous tied-axis stepping follows Falcor.
@group(0) @binding(0) var<storage,read> occupied:array<u32>;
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
fn is_occupied(v:vec3<i32>)->bool {
    let p=vec3<u32>(v);let i=(p.z*NY+p.y)*NX+p.x;
    if(BITSET) {return ((occupied[i/32u]>>(i%32u))&1u)!=0u;}
    return occupied[i]!=0u;
}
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
    var level=LEVELS;
    var visits=0u;var hit=0.0;
    while(all(voxel>=vec3<i32>(0)) && all(voxel<vec3<i32>(i32(NX),i32(NY),i32(NZ))) && t<end && visits<MAX_VISITS*8u) {
        visits++;
        let size=1i<<level;
        let block=(voxel>>vec3<u32>(level))<<vec3<u32>(level);
        var has_occupancy=false;
        if(level==0u) {has_occupancy=is_occupied(voxel);} else {
            let info=LEVEL_INFO[level-1u];
            let v=vec3<u32>(voxel)>>vec3<u32>(level);
            has_occupancy=hierarchy[info.w+(v.z*info.y+v.y)*info.x+v.x]!=0u;
        }
        if(has_occupancy) {
            if(level==0u) {hit=1.0;break;}
            level--;continue;
        }
        // Variable-size aligned-node DDA, following NanoVDB HDDA init/update/step.
        // Compute crossings from the original ray to avoid accumulated additions.
        let inverse=vec3<f32>(signs)*delta;
        let boundary=block+select(vec3<i32>(0),vec3<i32>(size),dir>vec3<f32>(0));
        let crossing=select((vec3<f32>(boundary)-grid_origin)*inverse,vec3<f32>(1e30),dir==vec3<f32>(0));
        let closest=min(crossing.x,min(crossing.y,crossing.z));
        let old_voxel=voxel;
        let position=grid_origin+(dir/CELL)*closest;
        // Clamp non-crossing axes inside the previous node (NanoVDB update idea).
        // Crossed axes are assigned integers, so no epsilon can skip thin cells.
        voxel=clamp(vec3<i32>(floor(position)),block,block+size-1);
        let crossed=crossing<=vec3<f32>(closest);
        voxel=select(voxel,block+select(vec3<i32>(-1),vec3<i32>(size),dir>vec3<f32>(0)),crossed);
        // Correct floor rounding near internal leaf boundaries via boundary times.
        let lower=(vec3<f32>(voxel)-grid_origin)*inverse;
        let upper=(vec3<f32>(voxel+1)-grid_origin)*inverse;
        let positive=dir>vec3<f32>(0);
        let decrease=select(lower<=vec3<f32>(closest),lower>vec3<f32>(closest),positive);
        let increase=select(upper>vec3<f32>(closest),upper<=vec3<f32>(closest),positive);
        let correct=(!crossed)&(dir!=vec3<f32>(0));
        voxel+=select(vec3<i32>(0),vec3<i32>(1),correct&increase)-select(vec3<i32>(0),vec3<i32>(1),correct&decrease);
        voxel=select(clamp(voxel,block,block+size-1),voxel,crossed);
        t=max(t,closest);
        if(any(voxel<vec3<i32>(0)) || any(voxel>=vec3<i32>(i32(NX),i32(NY),i32(NZ)))) {break;}
        let changed=vec3<u32>(old_voxel)^vec3<u32>(voxel);
        let bits=changed.x|changed.y|changed.z;
        // Return only to the highest sibling crossed; ancestors remain known occupied.
        if(bits!=0u) {level=min(LEVELS,max(level,firstLeadingBit(bits)));}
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
