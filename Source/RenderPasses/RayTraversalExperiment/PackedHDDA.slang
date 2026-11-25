// Slang port of scripts/sdf-benchmark/trace_hdda_packed.wgsl; same traversal and boundary rules.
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
    let inverse=float3(signs)*delta;
    var leaf_next=float3(1e30);
    var cached_cell=int3(-1);
    var level=6u;
    var cached_mask=uint2(0);
    var visits=0u;var hit=0.0;
    while(t<end && visits<MAX_VISITS*8u) {
        visits++;
        // Hot path: cached 4^3 block, ordinary DDA with no reconstruction.
        if(level==0u) {
            let local=uint3(voxel)&uint3(3u);
            let bit=local.z*16u+local.y*4u+local.x;
            let word=select(cached_mask.x,cached_mask.y,bit>=32u);
            if(((word>>(bit&31u))&1u)!=0u) {hit=1.0;break;}
            let closest=min(leaf_next.x,min(leaf_next.y,leaf_next.z));
            let crossed=leaf_next<=float3(closest);
            let old_voxel=voxel;
            voxel+=select(int3(0),int3(1),crossed)*signs;
            t=closest;
            if(any(voxel<int3(0)) || any(voxel>=int3(int(NX),int(NY),int(NZ)))) {break;}
            if(FULL_BINARY && any((voxel>>uint3(1u))!=(old_voxel>>uint3(1u)))) {
                let changed=uint3(old_voxel)^uint3(voxel);
                level=min(6u,firstbithigh(changed.x|changed.y|changed.z));
            } else if(any((voxel>>uint3(2u))!=cached_cell)) {
                level=2u;
                if(any((voxel>>uint3(3u))!=(old_voxel>>uint3(3u)))) {level=3u;}
                if(any((voxel>>uint3(6u))!=(old_voxel>>uint3(6u)))) {level=6u;}
            } else {
                let boundary=float3(voxel+max(signs,int3(0)));
                leaf_next=select(leaf_next,(boundary-grid_origin)*inverse,crossed);
            }
            continue;
        }
        let size=1<<level;
        let block=(voxel>>uint3(level))<<uint3(level);
        var has_occupancy=false;
        if(FULL_BINARY && level==1u) {
            let local=uint3(voxel)&uint3(3u);
            let word=select(cached_mask.x,cached_mask.y,local.z>=2u);
            let shift=(local.y&2u)*4u+(local.x&2u);
            has_occupancy=((word>>shift)&0x00330033u)!=0u;
        } else if(level==2u) {
            let v=uint3(voxel)>>uint3(2u);
            cached_cell=int3(v);
            let i=((v.z*B4Y+v.y)*B4X+v.x)*2u;
            cached_mask=uint2(packed[i],packed[i+1u]);
            has_occupancy=(cached_mask.x|cached_mask.y)!=0u;
        } else {
            let v=uint3(voxel)>>uint3(level);
            var i=(v.z*B8Y+v.y)*B8X+v.x;var offset=R8_OFFSET;
            if(FULL_BINARY && level==4u) {i=(v.z*B16Y+v.y)*B16X+v.x;offset=R16_OFFSET;}
            if(FULL_BINARY && level==5u) {i=(v.z*B32Y+v.y)*B32X+v.x;offset=R32_OFFSET;}
            if(level==6u) {i=(v.z*B64Y+v.y)*B64X+v.x;offset=R64_OFFSET;}
            has_occupancy=((packed[offset+i/32u]>>(i%32u))&1u)!=0u;
        }
        if(has_occupancy) {
            if(FULL_BINARY) {
                level--;
                if(level==0u) {
                    let boundary=float3(voxel+max(signs,int3(0)));
                    leaf_next=select((boundary-grid_origin)*inverse,float3(1e30),dir==float3(0));
                }
            } else if(level==6u) {level=3u;} else if(level==3u) {level=2u;} else {
                level=0u;
                let boundary=float3(voxel+max(signs,int3(0)));
                leaf_next=select((boundary-grid_origin)*inverse,float3(1e30),dir==float3(0));
            }
            continue;
        }
        // Variable-size aligned-node DDA, following NanoVDB HDDA init/update/step.
        // Compute crossings from the original ray to avoid accumulated additions.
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
        if(bits!=0u) {
            let crossed_level=firstbithigh(bits);
            var ascend=0u;
            if(crossed_level>=6u) {ascend=6u;} else if(crossed_level>=3u) {ascend=3u;} else if(crossed_level>=2u) {ascend=2u;}
            if(FULL_BINARY) {ascend=min(6u,crossed_level);}
            level=max(level,ascend);
        }
    }
    let exhausted=visits>=MAX_VISITS*8u && hit==0.0 && t<end;
    return float4(t,float(visits),hit,select(0.0,2.0,exhausted));
}
