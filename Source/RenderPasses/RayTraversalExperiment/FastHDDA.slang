// Slang port of scripts/sdf-benchmark/trace_fast_hdda.wgsl; same traversal and boundary rules.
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
    // Once Human GDC 2025, slides 123/128: unified StepFastHDDA, no PrepareDDA.
    // Keep the current packed layout and 64/8/4/1 sizes to isolate traversal.
    var level=3u;
    var cached_mask=uint2(0);
    var visits=0u;var hit=0.0;
    while(all(voxel>=int3(0)) && all(voxel<int3(int(NX),int(NY),int(NZ))) && t<end && visits<MAX_VISITS*8u) {
        visits++;
        let shift=(0x6320u>>(level*4u))&15u;
        let size=1<<shift;
        let block=(voxel>>uint3(shift))<<uint3(shift);
        let v=uint3(voxel)>>uint3(shift);
        var has_occupancy=false;
        if(level==0u) {
            let local=uint3(voxel)&uint3(3u);
            let bit=local.z*16u+local.y*4u+local.x;
            has_occupancy=((select(cached_mask.x,cached_mask.y,bit>=32u)>>(bit&31u))&1u)!=0u;
        } else if(level==1u) {
            let i=((v.z*B4Y+v.y)*B4X+v.x)*2u;
            cached_mask=uint2(packed[i],packed[i+1u]);
            has_occupancy=(cached_mask.x|cached_mask.y)!=0u;
        } else {
            var i=(v.z*B8Y+v.y)*B8X+v.x;var offset=R8_OFFSET;
            if(level==3u) {i=(v.z*B64Y+v.y)*B64X+v.x;offset=R64_OFFSET;}
            has_occupancy=((packed[offset+i/32u]>>(i%32u))&1u)!=0u;
        }
        if(has_occupancy && level==0u) {hit=1.0;break;}
        // All hierarchy levels share the same boundary calculation and advance.
        let boundary=block+select(int3(0),int3(size),dir>float3(0));
        let crossing=select((float3(boundary)-grid_origin)*inverse,float3(1e30),dir==float3(0));
        let closest=min(crossing.x,min(crossing.y,crossing.z));
        let position=grid_origin+(dir/CELL)*closest;
        var entered=clamp(int3(floor(position)),block,block+size-1);
        let crossed=crossing<=float3(closest);
        entered=select(entered,block+select(int3(-1),int3(size),dir>float3(0)),crossed);
        // Preserve the existing exact-boundary control instead of slide epsilon.
        let lower=(float3(entered)-grid_origin)*inverse;
        let upper=(float3(entered+1)-grid_origin)*inverse;
        let positive=dir>float3(0);
        let decrease=select(lower<=float3(closest),lower>float3(closest),positive);
        let increase=select(upper>float3(closest),upper<=float3(closest),positive);
        let correct=(!crossed)&(dir!=float3(0));
        entered+=select(int3(0),int3(1),correct&increase)-select(int3(0),int3(1),correct&decrease);
        entered=select(clamp(entered,block,block+size-1),entered,crossed);
        // Occupied: descend without moving. Empty: advance on the same path.
        level-=select(0u,1u,has_occupancy);
        let old_voxel=voxel;
        voxel=select(entered,voxel,has_occupancy);
        t=select(max(t,closest),t,has_occupancy);
        // Determine parent exits from integer node changes. Float exit times can
        // compare equal before the voxel actually leaves a parent under DXIL,
        // repeatedly descending/ascending at t == exit without making progress.
        // This preserves unified stepping and avoids an epsilon or DDA restart.
        let changed=uint3(old_voxel)^uint3(voxel);
        let bits=changed.x|changed.y|changed.z;
        level+=select(0u,1u,level==0u && bits>=4u);
        level+=select(0u,1u,level==1u && bits>=8u);
        level+=select(0u,1u,level==2u && bits>=64u);
    }
    let exhausted=visits>=MAX_VISITS*8u && hit==0.0 && t<end;
    return float4(t,float(visits),hit,select(0.0,2.0,exhausted));
}
