// Single-grid Godot-style probe marching applied to camera primary rays.
@group(0) @binding(0) var field:texture_3d<f32>;
@group(0) @binding(1) var<storage,read_write> output:array<vec4<f32>>;
@group(0) @binding(2) var field_sampler:sampler;
const NX:u32=$NXu; const NY:u32=$NYu; const NZ:u32=$NZu;
const WIDTH:u32=$WIDTHu; const HEIGHT:u32=$HEIGHTu;
const CELL:f32=$CELL;
const LO:vec3<f32>=vec3<f32>($LO);
const HI:vec3<f32>=LO+vec3<f32>(f32(NX-1u),f32(NY-1u),f32(NZ-1u))*CELL;
fn distance_cells(p:vec3<f32>)->f32 {
    // Integer grid positions represent texel centers in our voxelizer.
    let uvw=((p-LO)/CELL+0.5)/vec3<f32>(f32(NX),f32(NY),f32(NZ));
    return textureSampleLevel(field,field_sampler,uvw,0.0).r*255.0-1.0;
}
@compute @workgroup_size(8,8)
fn main(@builtin(global_invocation_id) id:vec3<u32>) {
    if(id.x>=WIDTH || id.y>=HEIGHT) {return;}
    let origin=vec3<f32>(-9.0,1.6,0.0);
    let forward=normalize(vec3<f32>(17.0,0.9,0.0));
    let right=normalize(cross(forward,vec3<f32>(0,1,0)));
    let up=cross(right,forward);
    let uv=(vec2<f32>(id.xy)+0.5)/vec2<f32>(f32(WIDTH),f32(HEIGHT))*2.0-1.0;
    let dir=normalize(forward+right*uv.x*(f32(WIDTH)/f32(HEIGHT))*(12.0/18.0)-up*uv.y*(12.0/18.0));
    let aa=(LO-origin)/dir; let bb=(HI-origin)/dir;
    let near=min(aa,bb); let far=max(aa,bb);
    var t=max(0.0,max(near.x,max(near.y,near.z)));
    let end=min(far.x,min(far.y,far.z));
    var steps=0u; var hit=0.0;
    for(var i=0u;i<512u;i++) {
        if(t>=end) {break;}
        steps=i+1u;
        let d=distance_cells(origin+dir*t);
        if(d<0.05) {hit=1.0;break;}
        t+=d*CELL;
    }
    output[id.y*WIDTH+id.x]=vec4<f32>(t,f32(steps),hit,select(0.0,1.0,steps==512u && hit==0.0 && t<end));
}
