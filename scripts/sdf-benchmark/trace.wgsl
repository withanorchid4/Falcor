// Basic sphere tracing of a sampled mesh-shell SDF. No BVH or over-relaxation.
@group(0) @binding(0) var<storage, read> field: array<f32>;
@group(0) @binding(1) var<storage, read_write> output: array<vec4<f32>>;
const NX: u32 = $NXu;
const NY: u32 = $NYu;
const NZ: u32 = $NZu;
const WIDTH: u32 = $WIDTHu;
const HEIGHT: u32 = $HEIGHTu;
const CELL: f32 = $CELL;
const LO: vec3<f32> = vec3<f32>($LO);
const HI: vec3<f32> = LO + vec3<f32>(f32(NX-1u),f32(NY-1u),f32(NZ-1u))*CELL;
fn value(p: vec3<u32>) -> f32 { return field[(p.z*NY+p.y)*NX+p.x]; }
fn sdf(p: vec3<f32>) -> f32 {
    let q = clamp((p-LO)/CELL, vec3<f32>(0.0), vec3<f32>(f32(NX-1u),f32(NY-1u),f32(NZ-1u)));
    let a = min(vec3<u32>(q), vec3<u32>(NX-2u,NY-2u,NZ-2u));
    let f = q-vec3<f32>(a);
    let x00=mix(value(a),value(a+vec3<u32>(1,0,0)),f.x);
    let x10=mix(value(a+vec3<u32>(0,1,0)),value(a+vec3<u32>(1,1,0)),f.x);
    let x01=mix(value(a+vec3<u32>(0,0,1)),value(a+vec3<u32>(1,0,1)),f.x);
    let x11=mix(value(a+vec3<u32>(0,1,1)),value(a+vec3<u32>(1,1,1)),f.x);
    return mix(mix(x00,x10,f.y),mix(x01,x11,f.y),f.z);
}
@compute @workgroup_size(8,8)
fn main(@builtin(global_invocation_id) id: vec3<u32>) {
    if(id.x>=WIDTH || id.y>=HEIGHT) { return; }
    let origin=vec3<f32>(-9.0,1.6,0.0);
    let forward=normalize(vec3<f32>(17.0,0.9,0.0));
    let right=normalize(cross(forward,vec3<f32>(0,1,0)));
    let up=cross(right,forward);
    let uv=(vec2<f32>(id.xy)+0.5)/vec2<f32>(f32(WIDTH),f32(HEIGHT))*2.0-1.0;
    let dir=normalize(forward+right*uv.x*(f32(WIDTH)/f32(HEIGHT))*(12.0/18.0)-up*uv.y*(12.0/18.0));
    let aa=(LO-origin)/dir;
    let bb=(HI-origin)/dir;
    let near=min(aa,bb); let far=max(aa,bb);
    var t=max(0.0,max(near.x,max(near.y,near.z)));
    let end=min(far.x,min(far.y,far.z));
    var steps=0u; var hit=0.0;
    for(var i=0u;i<512u;i++) {
        if(t>end) { break; }
        steps=i+1u;
        let d=sdf(origin+dir*t);
        if(d<=CELL*0.05) { hit=1.0; break; }
        // Conservative for interpolated 1-Lipschitz samples. With approximate
        // JFA seeds this is only a heuristic, not a strict no-overshoot guarantee.
        t+=d*0.577350269;
    }
    output[id.y*WIDTH+id.x]=vec4<f32>(t,f32(steps),hit,select(0.0,1.0,steps==512u && hit==0.0 && t<=end));
}
