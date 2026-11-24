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
// Preserve the original incremental benchmark; absolute times are a validation control.
const ABSOLUTE_TIMES:bool=$ABSOLUTE_TIMES;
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
    var q=(origin+dir*t-LO)/CELL+0.5;
    if(ABSOLUTE_TIMES) {q=grid_origin+(dir/CELL)*t;}
    var voxel=vec3<i32>(floor(q));
    var signs=vec3<i32>(0);var next=vec3<f32>(1e30);var delta=vec3<f32>(0);
    for(var a=0u;a<3u;a++) {
        // At an exact boundary select the cell entered by the ray.
        if(dir[a]<0.0 && q[a]==floor(q[a])) {voxel[a]-=1;}
        voxel[a]=clamp(voxel[a],0,vec3<i32>(i32(NX),i32(NY),i32(NZ))[a]-1);
        if(dir[a]>0.0) {
            signs[a]=1;delta[a]=CELL/dir[a];
            next[a]=t+(f32(voxel[a]+1)-q[a])*delta[a];
            if(ABSOLUTE_TIMES) {next[a]=(f32(voxel[a]+1)-grid_origin[a])*delta[a];}
        } else if(dir[a]<0.0) {
            signs[a]=-1;delta[a]=-CELL/dir[a];
            next[a]=t+(q[a]-f32(voxel[a]))*delta[a];
            if(ABSOLUTE_TIMES) {next[a]=(grid_origin[a]-f32(voxel[a]))*delta[a];}
        }
    }
    var visits=0u;var hit=0.0;
    while(all(voxel>=vec3<i32>(0)) && all(voxel<vec3<i32>(i32(NX),i32(NY),i32(NZ))) && t<end && visits<MAX_VISITS) {
        visits++;
        if(is_occupied(voxel)) {hit=1.0;break;}
        let closest=min(next.x,min(next.y,next.z));
        // Ties cross all tied axes: don't visit cells touched only at an edge.
        let mask=vec3<i32>(select(vec3<u32>(0),vec3<u32>(1),next<=vec3<f32>(closest)));
        voxel+=mask*signs;
        if(ABSOLUTE_TIMES) {
            let boundary=vec3<f32>(voxel+max(signs,vec3<i32>(0)));
            let absolute=(boundary-grid_origin)*vec3<f32>(signs)*delta;
            next=select(next,absolute,mask!=vec3<i32>(0));
        } else {next+=vec3<f32>(mask)*delta;}
        t=closest;
    }
    let exhausted=visits>=MAX_VISITS && hit==0.0 && t<end;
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
