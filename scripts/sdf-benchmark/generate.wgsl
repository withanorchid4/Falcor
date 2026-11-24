// Original compute voxelizer + full-resolution 3D jump flooding.
// Cells are centered on integer grid coordinates; triangles are in grid space.
const NX:u32=$NXu; const NY:u32=$NYu; const NZ:u32=$NZu;
const TILE_COUNT:u32=$TILE_COUNTu;
const CELL:f32=$CELL;
const ROW_WORDS:u32=$ROW_WORDSu;
@group(0) @binding(0) var<storage,read_write> occupied:array<atomic<u32>>;
@group(0) @binding(1) var<storage,read> triangles:array<vec4<f32>>;
@group(0) @binding(2) var<storage,read> tiles:array<vec4<u32>>;
@group(0) @binding(3) var<storage,read> source:array<u32>;
@group(0) @binding(4) var<storage,read_write> destination:array<u32>;
@group(0) @binding(5) var<storage,read_write> field:array<f32>;
struct Params { step:u32, pad0:u32, pad1:u32, pad2:u32 }
@group(0) @binding(6) var<uniform> params:Params;
@group(0) @binding(7) var<storage,read_write> packed_field:array<u32>;
fn index(p:vec3<u32>)->u32 {return (p.z*NY+p.y)*NX+p.x;}
fn position(i:u32)->vec3<f32> {return vec3<f32>(f32(i%NX),f32((i/NX)%NY),f32(i/(NX*NY)));}
fn outside(p:vec3<u32>)->bool {return any(p>=vec3<u32>(NX,NY,NZ));}
fn separated(axis:vec3<f32>,a:vec3<f32>,b:vec3<f32>,c:vec3<f32>)->bool {
    let aa=dot(axis,a); let bb=dot(axis,b); let cc=dot(axis,c);
    let radius=dot(abs(axis),vec3<f32>(0.50001));
    return min(aa,min(bb,cc))>radius || max(aa,max(bb,cc)) < -radius;
}
fn overlaps(center:vec3<f32>,v0:vec3<f32>,v1:vec3<f32>,v2:vec3<f32>)->bool {
    let a=v0-center; let b=v1-center; let c=v2-center;
    if(any(min(a,min(b,c))>vec3<f32>(0.50001)) || any(max(a,max(b,c))<vec3<f32>(-0.50001))) {return false;}
    let e0=b-a; let e1=c-b; let e2=a-c;
    if(separated(cross(e0,e1),a,b,c)) {return false;}
    let edges=array<vec3<f32>,3>(e0,e1,e2);
    for(var e=0u;e<3u;e++) {
        let edge=edges[e];
        if(separated(vec3<f32>(0,-edge.z,edge.y),a,b,c) ||
           separated(vec3<f32>(edge.z,0,-edge.x),a,b,c) ||
           separated(vec3<f32>(-edge.y,edge.x,0),a,b,c)) {return false;}
    }
    return true;
}
@compute @workgroup_size(4,4,4)
fn clear(@builtin(global_invocation_id) p:vec3<u32>) {
    if(!outside(p)) {atomicStore(&occupied[index(p)],0u);}
}
@compute @workgroup_size(8,8)
fn voxelize(@builtin(workgroup_id) group:vec3<u32>,@builtin(local_invocation_id) local:vec3<u32>) {
    let ti=group.x+group.y*65535u;
    if(ti>=TILE_COUNT) {return;}
    let tile=tiles[ti]; let dominant=tile.w;
    var u=0u; var v=1u;
    if(dominant==0u) {u=1u;v=2u;} else if(dominant==1u) {u=0u;v=2u;}
    let a=triangles[tile.x*3u].xyz;
    let b=triangles[tile.x*3u+1u].xyz;
    let c=triangles[tile.x*3u+2u].xyz;
    let n=cross(b-a,c-a);
    if(abs(n[dominant])<1e-12) {return;}
    let x=f32(tile.y+local.x); let y=f32(tile.z+local.y);
    let depth=a[dominant]-(n[u]*(x-a[u])+n[v]*(y-a[v]))/n[dominant];
    let radius=0.5*(abs(n[u])+abs(n[v]))/abs(n[dominant]);
    let start=i32(ceil(depth-radius-0.50001));
    let end=i32(floor(depth+radius+0.50001));
    for(var z=start;z<=end;z++) {
        var p=vec3<i32>(0); p[u]=i32(x); p[v]=i32(y); p[dominant]=z;
        if(any(p<vec3<i32>(0)) || outside(vec3<u32>(p))) {continue;}
        if(overlaps(vec3<f32>(p),a,b,c)) {atomicStore(&occupied[index(vec3<u32>(p))],1u);}
    }
}
@compute @workgroup_size(4,4,4)
fn initialize(@builtin(global_invocation_id) p:vec3<u32>) {
    if(outside(p)) {return;}
    let i=index(p);
    destination[i]=select(0xffffffffu,i,atomicLoad(&occupied[i])!=0u);
}
@compute @workgroup_size(4,4,4)
fn jump(@builtin(global_invocation_id) p:vec3<u32>) {
    if(outside(p)) {return;}
    let i=index(p); var best=source[i];
    if(best==i) {destination[i]=i;return;}
    var distance=1e30;
    if(best!=0xffffffffu) {let d=position(best)-vec3<f32>(p);distance=dot(d,d);}
    for(var z=-1;z<=1;z++) {for(var y=-1;y<=1;y++) {for(var x=-1;x<=1;x++) {
        let q=vec3<i32>(p)+vec3<i32>(x,y,z)*i32(params.step);
        if(any(q<vec3<i32>(0)) || outside(vec3<u32>(q))) {continue;}
        let seed=source[index(vec3<u32>(q))];
        if(seed==0xffffffffu) {continue;}
        let d=position(seed)-vec3<f32>(p); let d2=dot(d,d);
        if(d2<distance) {best=seed;distance=d2;}
    }}}
    destination[i]=best;
}
@compute @workgroup_size(4,4,4)
fn store(@builtin(global_invocation_id) p:vec3<u32>) {
    if(outside(p)) {return;}
    let i=index(p); let seed=source[i];
    // Approximate occupied-cell distance with a half-diagonal support radius.
    // This is a voxel-surface field, not an interior/exterior signed solid field.
    var d=1e10;
    if(seed!=0xffffffffu) {d=(length(position(seed)-vec3<f32>(p))-0.866025404)*CELL;}
    field[i]=d;
}
fn godot_byte(p:vec3<u32>)->u32 {
    if(outside(p)) {return 255u;}
    let i=index(p);let seed=source[i];
    if(seed==i) {return 0u;}
    if(seed==0xffffffffu) {return 255u;}
    let d=1.0+length(position(seed)-vec3<f32>(p));
    // Equivalent to quantizing d/255 into R8_UNORM, within rounding precision.
    return u32(floor(clamp(d,0.0,255.0)+0.5));
}
@compute @workgroup_size(4,4,4)
fn store_r8(@builtin(global_invocation_id) p:vec3<u32>) {
    if(p.x>=ROW_WORDS || p.y>=NY || p.z>=NZ) {return;}
    let x=p.x*4u;
    let a=godot_byte(vec3<u32>(x,p.y,p.z));
    let b=godot_byte(vec3<u32>(x+1u,p.y,p.z));
    let c=godot_byte(vec3<u32>(x+2u,p.y,p.z));
    let d=godot_byte(vec3<u32>(x+3u,p.y,p.z));
    packed_field[(p.z*NY+p.y)*ROW_WORDS+p.x]=a|(b<<8u)|(c<<16u)|(d<<24u);
}
