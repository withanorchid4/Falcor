// Slang port of scripts/sdf-benchmark/trace_hdda.wgsl; same traversal and boundary rules.
bool is_occupied(int3 v) {
    let p=uint3(v);let i=(p.z*NY+p.y)*NX+p.x;
    if(BITSET) {return ((occupied[i/32u]>>(i%32u))&1u)!=0u;}
    return occupied[i]!=0u;
}
float4 traverse(float3 origin,float3 dir) {
    var t=0.0;var end=1e30;
    for(var a=0u;a<3u;a++) {
        // Explicit +/- zero handling avoids 0*infinity at slab boundaries.
        if(dir[a]==0.0) {
            if(origin[a]<BOX_MIN[a] || origin[a]>=BOX_MAX[a]) {return float4(0);}
        } else {
            let aa=(BOX_MIN[a]-origin[a])/dir[a];
            let bb=(BOX_MAX[a]-origin[a])/dir[a];
            t=max(t,min(aa,bb));end=min(end,max(aa,bb));
        }
    }
    if(t>=end) {return float4(0);}
    let grid_origin=(origin-LO)/CELL+0.5;
    let q=grid_origin+(dir/CELL)*t;
    var voxel=int3(floor(q));
    var signs=int3(0);var next=float3(1e30);var delta=float3(0);
    for(var a=0u;a<3u;a++) {
        // At an exact boundary select the cell entered by the ray.
        if(dir[a]<0.0 && q[a]==floor(q[a])) {voxel[a]-=1;}
        voxel[a]=clamp(voxel[a],0,int3(int(NX),int(NY),int(NZ))[a]-1);
        if(dir[a]>0.0) {
            signs[a]=1;delta[a]=CELL/dir[a];
            next[a]=(float(voxel[a]+1)-grid_origin[a])*delta[a];
        } else if(dir[a]<0.0) {
            signs[a]=-1;delta[a]=-CELL/dir[a];
            next[a]=(grid_origin[a]-float(voxel[a]))*delta[a];
        }
    }
    var level=LEVELS;
    var visits=0u;var hit=0.0;
    while(all(voxel>=int3(0)) && all(voxel<int3(int(NX),int(NY),int(NZ))) && t<end && visits<MAX_VISITS*8u) {
        visits++;
        let size=1<<level;
        let block=(voxel>>uint3(level))<<uint3(level);
        var has_occupancy=false;
        if(level==0u) {has_occupancy=is_occupied(voxel);} else {
            let info=LEVEL_INFO[level-1u];
            let v=uint3(voxel)>>uint3(level);
            has_occupancy=hierarchy[info.w+(v.z*info.y+v.y)*info.x+v.x]!=0u;
        }
        if(has_occupancy) {
            if(level==0u) {hit=1.0;break;}
            level--;continue;
        }
        // Variable-size aligned-node DDA, following NanoVDB HDDA init/update/step.
        // Compute crossings from the original ray to avoid accumulated additions.
        let inverse=float3(signs)*delta;
        let boundary=block+select(int3(0),int3(size),dir>float3(0));
        let crossing=select((float3(boundary)-grid_origin)*inverse,float3(1e30),dir==float3(0));
        let closest=min(crossing.x,min(crossing.y,crossing.z));
        let old_voxel=voxel;
        let position=grid_origin+(dir/CELL)*closest;
        // Clamp non-crossing axes inside the previous node (NanoVDB update idea).
        // Crossed axes are assigned integers, so no epsilon can skip thin cells.
        voxel=clamp(int3(floor(position)),block,block+size-1);
        let crossed=crossing<=float3(closest);
        voxel=select(voxel,block+select(int3(-1),int3(size),dir>float3(0)),crossed);
        // Correct floor rounding near internal leaf boundaries via boundary times.
        let lower=(float3(voxel)-grid_origin)*inverse;
        let upper=(float3(voxel+1)-grid_origin)*inverse;
        let positive=dir>float3(0);
        let decrease=select(lower<=float3(closest),lower>float3(closest),positive);
        let increase=select(upper>float3(closest),upper<=float3(closest),positive);
        let correct=(!crossed)&(dir!=float3(0));
        voxel+=select(int3(0),int3(1),correct&increase)-select(int3(0),int3(1),correct&decrease);
        voxel=select(clamp(voxel,block,block+size-1),voxel,crossed);
        t=max(t,closest);
        if(any(voxel<int3(0)) || any(voxel>=int3(int(NX),int(NY),int(NZ)))) {break;}
        let changed=uint3(old_voxel)^uint3(voxel);
        let bits=changed.x|changed.y|changed.z;
        // Return only to the highest sibling crossed; ancestors remain known occupied.
        if(bits!=0u) {level=min(LEVELS,max(level,firstbithigh(bits)));}
    }
    let exhausted=visits>=MAX_VISITS*8u && hit==0.0 && t<end;
    return float4(t,float(visits),hit,select(0.0,2.0,exhausted));
}
