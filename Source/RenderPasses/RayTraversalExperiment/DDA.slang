// Slang port of scripts/sdf-benchmark/trace_dda.wgsl; same traversal and boundary rules.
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
    var q=(origin+dir*t-LO)/CELL+0.5;
    if(ABSOLUTE_TIMES) {q=grid_origin+(dir/CELL)*t;}
    var voxel=int3(floor(q));
    var signs=int3(0);var next=float3(1e30);var delta=float3(0);
    for(var a=0u;a<3u;a++) {
        // At an exact boundary select the cell entered by the ray.
        if(dir[a]<0.0 && q[a]==floor(q[a])) {voxel[a]-=1;}
        voxel[a]=clamp(voxel[a],0,int3(int(NX),int(NY),int(NZ))[a]-1);
        if(dir[a]>0.0) {
            signs[a]=1;delta[a]=CELL/dir[a];
            next[a]=t+(float(voxel[a]+1)-q[a])*delta[a];
            if(ABSOLUTE_TIMES) {next[a]=(float(voxel[a]+1)-grid_origin[a])*delta[a];}
        } else if(dir[a]<0.0) {
            signs[a]=-1;delta[a]=-CELL/dir[a];
            next[a]=t+(q[a]-float(voxel[a]))*delta[a];
            if(ABSOLUTE_TIMES) {next[a]=(grid_origin[a]-float(voxel[a]))*delta[a];}
        }
    }
    var visits=0u;var hit=0.0;
    while(all(voxel>=int3(0)) && all(voxel<int3(int(NX),int(NY),int(NZ))) && t<end && visits<MAX_VISITS) {
        visits++;
        if(is_occupied(voxel)) {hit=1.0;break;}
        let closest=min(next.x,min(next.y,next.z));
        // Ties cross all tied axes: don't visit cells touched only at an edge.
        let mask=int3(select(uint3(0),uint3(1),next<=float3(closest)));
        voxel+=mask*signs;
        if(ABSOLUTE_TIMES) {
            let boundary=float3(voxel+max(signs,int3(0)));
            let absolute=(boundary-grid_origin)*float3(signs)*delta;
            next=select(next,absolute,mask!=int3(0));
        } else {next+=float3(mask)*delta;}
        t=closest;
    }
    let exhausted=visits>=MAX_VISITS && hit==0.0 && t<end;
    return float4(t,float(visits),hit,select(0.0,2.0,exhausted));
}
