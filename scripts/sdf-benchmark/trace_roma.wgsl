// Original reproduction of Zeng et al. 2023, Algorithms 1/2; see roma.py.
@group(0) @binding(0) var<storage,read> occupied:array<u32>;
@group(0) @binding(1) var<storage,read_write> output:array<vec4<f32>>;
struct TestRay { origin:vec4<f32>, direction:vec4<f32> }
@group(0) @binding(2) var<storage,read> test_rays:array<TestRay>;
@group(0) @binding(3) var<storage,read_write> atlas0:array<u32>;
@group(0) @binding(4) var<storage,read_write> atlas1:array<u32>;
@group(0) @binding(6) var<storage,read_write> atlas2:array<u32>;
struct View { right:vec4<f32>, up:vec4<f32>, forward:vec4<f32>, lo:vec4<f32>, shape:vec4<u32> }
@group(0) @binding(5) var<storage,read> views:array<View>;
const NX:u32=$NXu; const NY:u32=$NYu; const NZ:u32=$NZu;
const WIDTH:u32=$WIDTHu; const HEIGHT:u32=$HEIGHTu; const RAY_COUNT:u32=$RAY_COUNTu;
const CELL:f32=$CELL; const LO:vec3<f32>=vec3<f32>($LO);
const DIMS:vec3<u32>=vec3<u32>(NX,NY,NZ);
const CENTER:vec3<f32>=LO+(vec3<f32>(DIMS)-1.0)*0.5*CELL;
const BITSET:bool=$BITSET; const ANGULAR:u32=$ROMA_ANGULARu;
const SPLIT:u32=$ROMA_SPLITu; const SNAP:bool=$ROMA_SNAP;
const ANY_HIT:bool=$ROMA_ANY_HIT;const TMIN:f32=$ROMA_TMIN;const TMAX:f32=$ROMA_TMAX;
fn read_word(i:u32)->u32 {if(i<SPLIT){return atlas0[i];}if(i<2u*SPLIT){return atlas1[i-SPLIT];}return atlas2[i-2u*SPLIT];}
fn write_word(i:u32,v:u32) {if(i<SPLIT){atlas0[i]=v;}else if(i<2u*SPLIT){atlas1[i-SPLIT]=v;}else{atlas2[i-2u*SPLIT]=v;}}
fn base_value(p:vec3<i32>)->u32 {
    if(any(p<vec3<i32>(0)) || any(p>=vec3<i32>(DIMS))){return 0u;}
    let q=vec3<u32>(p);let i=(q.z*NY+q.y)*NX+q.x;
    if(BITSET){return (occupied[i/32u]>>(i%32u))&1u;}return occupied[i];
}
@compute @workgroup_size(256)
fn generate(@builtin(global_invocation_id) id:vec3<u32>) {
    let v=views[id.z];let shape=v.shape.xyz;let depth_words=(shape.z+31u)/32u;
    let i=id.x+id.y*65535u*256u;
    if(i>=shape.x*shape.y*depth_words){return;}
    let column=i/depth_words;let wz=i%depth_words;
    let xy=vec2<u32>(column%shape.x,column/shape.x);
    var bits=0u;
    for(var b=0u;b<32u;b++) {
        let z=wz*32u+b;if(z>=shape.z){break;}
        let scale=vec3<f32>(v.right.w,v.up.w,v.forward.w);
        let p=v.lo.xyz+vec3<f32>(f32(xy.x)+0.5,f32(xy.y)+0.5,f32(z)+0.5)*scale;
        let source=v.right.xyz*p.x+v.up.xyz*p.y+v.forward.xyz*p.z+vec3<f32>(DIMS)*0.5;
        if(base_value(vec3<i32>(floor(source)))!=0u){bits|=1u<<b;}
    }
    write_word(v.shape.w+i,bits);
}
// Inverse concentric disk -> square; hemisphere uses equal-area disk mapping.
fn choose_view(direction:vec3<f32>)->u32 {
    let d=select(direction,-direction,direction.y<0.0);
    let disk=vec2<f32>(d.x,d.z)/sqrt(1.0+d.y);
    let radius=length(disk);let phi=atan2(disk.y,disk.x);let quarter=0.7853981633974483;
    var square=vec2<f32>(0);
    if(radius>0.0) {
        if(abs(phi)<=quarter){square=vec2<f32>(radius,phi*radius/quarter);}
        else if(phi>quarter && phi<3.0*quarter){square=vec2<f32>((2.0*quarter-phi)*radius/quarter,radius);}
        else if(abs(phi)>=3.0*quarter){let a=-radius;let angle=phi-select(-4.0*quarter,4.0*quarter,phi>0.0);square=vec2<f32>(a,angle*a/quarter);}
        else {let b=-radius;square=vec2<f32>((-2.0*quarter-phi)*b/quarter,b);}
    }
    let bin=vec2<u32>(clamp(floor((square+1.0)*0.5*f32(ANGULAR)),vec2<f32>(0),vec2<f32>(f32(ANGULAR-1u))));
    return bin.y*ANGULAR+bin.x;
}
fn traverse(origin:vec3<f32>,direction:vec3<f32>)->vec4<f32> {
    let v=views[choose_view(direction)];let shape=vec3<i32>(v.shape.xyz);
    let p=(origin-CENTER)/CELL;
    let scale=vec3<f32>(v.right.w,v.up.w,v.forward.w);
    let o=(vec3<f32>(dot(p,v.right.xyz),dot(p,v.up.xyz),dot(p,v.forward.xyz))-v.lo.xyz)/scale;
    var d=vec3<f32>(dot(direction,v.right.xyz),dot(direction,v.up.xyz),dot(direction,v.forward.xyz))/(CELL*scale);
    if(SNAP){d=vec3<f32>(0.0,0.0,select(-1.0,1.0,dot(direction,v.forward.xyz)>=0.0))/(CELL*scale);}
    var t=TMIN;var end=TMAX;
    for(var a=0u;a<3u;a++){
        if(d[a]==0.0){if(o[a]<0.0 || o[a]>=f32(shape[a])){return vec4<f32>(0);}}
        else {let aa=-o[a]/d[a];let bb=(f32(shape[a])-o[a])/d[a];t=max(t,min(aa,bb));end=min(end,max(aa,bb));}
    }
    if(t>=end){return vec4<f32>(0);}
    let q=o+d*t;var xy=vec2<i32>(floor(q.xy));
    var sign_xy=vec2<i32>(0);var next=vec2<f32>(1e30);
    for(var a=0u;a<2u;a++){
        if(d[a]<0.0 && q[a]==floor(q[a])){xy[a]-=1;}
        xy[a]=clamp(xy[a],0,shape[a]-1);
        if(d[a]>0.0){sign_xy[a]=1;next[a]=(f32(xy[a]+1)-o[a])/d[a];}
        else if(d[a]<0.0){sign_xy[a]=-1;next[a]=(f32(xy[a])-o[a])/d[a];}
    }
    let words=(v.shape.z+31u)/32u;var fetches=0u;var columns=0u;
    let max_columns=u32(shape.x+shape.y)+3u;
    while(all(xy>=vec2<i32>(0)) && all(xy<shape.xy) && t<end && columns<max_columns){
        columns++;
        let segment_end=min(end,min(next.x,next.y));
        let begin_z=o.z+d.z*t;let end_z=o.z+d.z*segment_end;
        var first=i32(floor(begin_z));var last=i32(floor(end_z));
        if(d.z<0.0 && begin_z==floor(begin_z)){first-=1;}
        if(d.z>0.0){last=i32(ceil(end_z))-1;}
        first=clamp(first,0,shape.z-1);last=clamp(last,0,shape.z-1);
        let low=min(first,last);let high=max(first,last);
        var word=first/32;let final_word=last/32;let word_step=select(-1,1,d.z>=0.0);
        loop {
            let index=v.shape.w+(u32(xy.y)*v.shape.x+u32(xy.x))*words+u32(word);
            let lo_bit=u32(max(0,low-word*32));let hi_bit=u32(min(31,high-word*32));
            let mask=(0xffffffffu<<lo_bit)&(0xffffffffu>>(31u-hi_bit));
            let bits=read_word(index)&mask;fetches++;
            if(bits!=0u){
                if(ANY_HIT){return vec4<f32>(t,f32(fetches),1.0,0.0);}
                let bit=select(firstLeadingBit(bits),firstTrailingBit(bits),d.z>=0.0);
                let z=word*32+i32(bit);var entry=t;
                if(d.z>0.0){entry=max(t,(f32(z)-o.z)/d.z);}
                else if(d.z<0.0){entry=max(t,(f32(z+1)-o.z)/d.z);}
                return vec4<f32>(entry,f32(fetches),1.0,0.0);
            }
            if(word==final_word){break;}word+=word_step;
        }
        if(SNAP){break;}
        let crossing=min(next.x,next.y);let axes=next<=vec2<f32>(crossing);
        xy+=select(vec2<i32>(0),sign_xy,axes);
        for(var a=0u;a<2u;a++){
            if(axes[a] && sign_xy[a]!=0){let boundary=xy[a]+max(sign_xy[a],0);next[a]=(f32(boundary)-o[a])/d[a];}
        }
        t=crossing;
    }
    let exhausted=columns>=max_columns && t<end && all(xy>=vec2<i32>(0)) && all(xy<shape.xy);
    return vec4<f32>(end,f32(fetches),0.0,select(0.0,2.0,exhausted));
}
@compute @workgroup_size(8,8)
fn main(@builtin(global_invocation_id) id:vec3<u32>) {
    if(id.x>=WIDTH || id.y>=HEIGHT){return;}
    let origin=vec3<f32>(-9.0,1.6,0.0);
    let forward=normalize(vec3<f32>(17.0,0.9,0.0));
    let right=normalize(cross(forward,vec3<f32>(0,1,0)));let up=cross(right,forward);
    let uv=(vec2<f32>(id.xy)+0.5)/vec2<f32>(f32(WIDTH),f32(HEIGHT))*2.0-1.0;
    let dir=normalize(forward+right*uv.x*(f32(WIDTH)/f32(HEIGHT))*(12.0/18.0)-up*uv.y*(12.0/18.0));
    output[id.y*WIDTH+id.x]=traverse(origin,dir);
}
@compute @workgroup_size(64)
fn test_main(@builtin(global_invocation_id) id:vec3<u32>){
    if(id.x>=RAY_COUNT){return;}output[id.x]=traverse(test_rays[id.x].origin.xyz,test_rays[id.x].direction.xyz);
}
