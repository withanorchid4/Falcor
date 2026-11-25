// Slang port of trace_roma.wgsl; same snap/column query semantics.
// Inverse concentric disk -> square; hemisphere uses equal-area disk mapping.
uint choose_view(float3 direction) {
    let d=select(direction,-direction,direction.y<0.0);
    let disk=float2(d.x,d.z)/sqrt(1.0+d.y);
    let radius=length(disk);let phi=atan2(disk.y,disk.x);let quarter=0.7853981633974483;
    var square=float2(0);
    if(radius>0.0) {
        if(abs(phi)<=quarter){square=float2(radius,phi*radius/quarter);}
        else if(phi>quarter && phi<3.0*quarter){square=float2((2.0*quarter-phi)*radius/quarter,radius);}
        else if(abs(phi)>=3.0*quarter){let a=-radius;let angle=phi-select(-4.0*quarter,4.0*quarter,phi>0.0);square=float2(a,angle*a/quarter);}
        else {let b=-radius;square=float2((-2.0*quarter-phi)*b/quarter,b);}
    }
    let bin=uint2(clamp(floor((square+1.0)*0.5*float(ANGULAR)),float2(0),float2(float(ANGULAR-1u))));
    return bin.y*ANGULAR+bin.x;
}
float4 traverse(float3 origin,float3 direction) {
    let v=views[choose_view(direction)];let shape=int3(v.shape.xyz);
    let p=(origin-CENTER)/CELL;
    let scale=float3(v.right.w,v.up.w,v.forward.w);
    let o=(float3(dot(p,v.right.xyz),dot(p,v.up.xyz),dot(p,v.forward.xyz))-v.lo.xyz)/scale;
    var d=float3(dot(direction,v.right.xyz),dot(direction,v.up.xyz),dot(direction,v.forward.xyz))/(CELL*scale);
    if(SNAP){d=float3(0.0,0.0,select(-1.0,1.0,dot(direction,v.forward.xyz)>=0.0))/(CELL*scale);}
    var t=TMIN;var end=TMAX;
    for(var a=0u;a<3u;a++){
        if(d[a]==0.0){if(o[a]<0.0 || o[a]>=float(shape[a])){return float4(0);}}
        else {let aa=-o[a]/d[a];let bb=(float(shape[a])-o[a])/d[a];t=max(t,min(aa,bb));end=min(end,max(aa,bb));}
    }
    if(t>=end){return float4(0);}
    let q=o+d*t;var xy=int2(floor(q.xy));
    var sign_xy=int2(0);var next=float2(1e30);
    for(var a=0u;a<2u;a++){
        if(d[a]<0.0 && q[a]==floor(q[a])){xy[a]-=1;}
        xy[a]=clamp(xy[a],0,shape[a]-1);
        if(d[a]>0.0){sign_xy[a]=1;next[a]=(float(xy[a]+1)-o[a])/d[a];}
        else if(d[a]<0.0){sign_xy[a]=-1;next[a]=(float(xy[a])-o[a])/d[a];}
    }
    let words=(v.shape.z+31u)/32u;var fetches=0u;var columns=0u;
    let max_columns=uint(shape.x+shape.y)+3u;
    while(all(xy>=int2(0)) && all(xy<shape.xy) && t<end && columns<max_columns){
        columns++;
        let segment_end=min(end,min(next.x,next.y));
        let begin_z=o.z+d.z*t;let end_z=o.z+d.z*segment_end;
        var first=int(floor(begin_z));var last=int(floor(end_z));
        if(d.z<0.0 && begin_z==floor(begin_z)){first-=1;}
        if(d.z>0.0){last=int(ceil(end_z))-1;}
        first=clamp(first,0,shape.z-1);last=clamp(last,0,shape.z-1);
        let low=min(first,last);let high=max(first,last);
        var word=first/32;let final_word=last/32;let word_step=select(-1,1,d.z>=0.0);
        while(true) {
            let index=v.shape.w+(uint(xy.y)*v.shape.x+uint(xy.x))*words+uint(word);
            let lo_bit=uint(max(0,low-word*32));let hi_bit=uint(min(31,high-word*32));
            let mask=(0xffffffffu<<lo_bit)&(0xffffffffu>>(31u-hi_bit));
            let bits=read_word(index)&mask;fetches++;
            if(bits!=0u){
                if(ANY_HIT){return float4(t,float(fetches),1.0,0.0);}
                let bit=select(firstbithigh(bits),firstbitlow(bits),d.z>=0.0);
                let z=word*32+int(bit);var entry=t;
                if(d.z>0.0){entry=max(t,(float(z)-o.z)/d.z);}
                else if(d.z<0.0){entry=max(t,(float(z+1)-o.z)/d.z);}
                return float4(entry,float(fetches),1.0,0.0);
            }
            if(word==final_word){break;}word+=word_step;
        }
        if(SNAP){break;}
        let crossing=min(next.x,next.y);let axes=next<=float2(crossing);
        xy+=select(int2(0),sign_xy,axes);
        for(var a=0u;a<2u;a++){
            if(axes[a] && sign_xy[a]!=0){let boundary=xy[a]+max(sign_xy[a],0);next[a]=(float(boundary)-o[a])/d[a];}
        }
        t=crossing;
    }
    let exhausted=columns>=max_columns && t<end && all(xy>=int2(0)) && all(xy<shape.xy);
    return float4(end,float(fetches),0.0,select(0.0,2.0,exhausted));
}
