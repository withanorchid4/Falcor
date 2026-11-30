// NVIDIA GVDB HDDA port. Copyright 2017 NVIDIA Corporation.
// SPDX-License-Identifier: Apache-2.0
// Upstream: NVIDIA/gvdb-voxels @ 8fa911ffbfd22c088cd5f003742b209bec83fb0c
// cuda_gvdb_dda.cuh HDDAState and cuda_gvdb_raycast.cuh rayCast.
// See GVDB_HDDA.md for the topology adapter and intentional safety fixes.
static const float GVDB_EPSILON = 0.001; // upstream VolumeGVDB default, index-space t
static const float GVDB_INF = 3.402823466e38;
struct GVDBHDDAState
{
    float3 pos, dir;
    int3 pStep;
    float3 tDel, t, tSide;
    int3 p, mask;
    [mutating] void SetFromRay(float3 startPos, float3 startDir, float3 startT)
    {
        pos=startPos; dir=startDir; pStep=int3(sign(dir)); t=startT;
    }
    [mutating] void Prepare(float3 vmin, float3 vdel)
    {
        float3 pFlt=(pos+t.x*dir-vmin)/vdel;
        p=int3(floor(pFlt));
        // At an exact negative-direction boundary re-enter the preceding child.
        // Required when restoring a parent after leaving its child.
        for(uint a=0;a<3;a++) if(dir[a]<0 && pFlt[a]==floor(pFlt[a])) p[a]--;
        for(uint a=0;a<3;a++)
        {
            // Upstream divides by zero here; explicitly disable parallel axes.
            if(dir[a]==0) { tDel[a]=0; tSide[a]=GVDB_INF; }
            else {
                tDel[a]=abs(vdel[a]/dir[a]);
                tSide[a]=((float(p[a])-pFlt[a]+0.5)*float(pStep[a])+0.5)*tDel[a]+t.x;
            }
        }
    }
    [mutating] void PrepareLeaf(float3 vmin)
    {
        float3 pFlt=pos+t.x*dir-vmin;
        p=int3(floor(pFlt));
        for(uint a=0;a<3;a++) {
            if(dir[a]<0 && pFlt[a]==floor(pFlt[a])) p[a]--;
            if(dir[a]==0) { tDel[a]=0;tSide[a]=GVDB_INF; }
            else {
                tDel[a]=abs(1.0/dir[a]);
                tSide[a]=((float(p[a])-pFlt[a]+0.5)*float(pStep[a])+0.5)*tDel[a];
            }
        }
    }
    [mutating] void Next()
    {
        mask=int3(int((tSide.x<tSide.y)&&(tSide.x<=tSide.z)),
                  int((tSide.y<tSide.z)&&(tSide.y<=tSide.x)),
                  int((tSide.z<tSide.x)&&(tSide.z<=tSide.y)));
        // Upstream produces mask==0 on a three-way tie. Select z to progress.
        if(!any(mask!=int3(0))) mask.z=1;
        t.y=mask.x!=0?tSide.x:(mask.y!=0?tSide.y:tSide.z);
    }
    [mutating] void Step() { t.x=t.y; tSide+=float3(mask)*tDel; p+=mask*pStep; }
};
bool gvdbActive(int3 voxel,uint level)
{
    if(any(voxel<int3(0)) || any(voxel>=int3(DIMS))) return false;
    if(level==0) {
        uint i=(uint(voxel.z)*NY+uint(voxel.y))*NX+uint(voxel.x);
        return ((occupied[i/32]>>(i%32))&1)!=0;
    }
    uint4 info=LEVEL_INFO[level-1]; uint3 v=uint3(voxel)>>level;
    return hierarchy[info.w+(v.z*info.y+v.y)*info.x+v.x]!=0;
}
bool gvdbVoxelBrick(float3 pos,float3 dir,float3 times,int3 vmin,inout uint visits,uint budget,out float hitT)
{
    GVDBHDDAState leaf;leaf.SetFromRay(pos,dir,times);leaf.PrepareLeaf(float3(vmin));
    hitT=0;
    while(visits<budget && all(leaf.p>=int3(0)) && all(leaf.p<int3(2))) {
        visits++;
        int3 voxel=vmin+leaf.p;
        if(gvdbActive(voxel,0)) {
            float nearT=0,farT=1e30;
            for(uint a=0;a<3;a++) if(dir[a]!=0) {
                float aa=(float(voxel[a])-pos[a])/dir[a];
                float bb=(float(voxel[a]+1)-pos[a])/dir[a];
                nearT=max(nearT,min(aa,bb));farT=min(farT,max(aa,bb));
            }
            if(nearT<=farT) {hitT=nearT;return true;}
        }
        leaf.Next();leaf.Step();
    }
    return false;
}
float4 traverse(float3 origin,float3 dir)
{
    // Preserve t by scaling the result back to world units, not normalizing dir.
    float3 pos=(origin-LO)/CELL+0.5;
    float entry=0, exit=1e30;
    for(uint a=0;a<3;a++) {
        if(dir[a]==0) { if(pos[a]<0 || pos[a]>=float(DIMS[a])) return float4(0); }
        else {
            float aa=-pos[a]/dir[a], bb=(float(DIMS[a])-pos[a])/dir[a];
            entry=max(entry,min(aa,bb)); exit=min(exit,max(aa,bb));
        }
    }
    if(entry>=exit || all(dir==float3(0))) return float4(0);
    // nodeid is represented by its aligned origin in our implicit binary tree.
    int3 nodeOrigin[7]; float tMax[7];
    uint lev=LEVELS; nodeOrigin[lev]=int3(0); tMax[lev]=exit-GVDB_EPSILON;
    GVDBHDDAState dda; dda.SetFromRay(pos,dir,float3(entry+GVDB_EPSILON,exit,0));
    dda.Prepare(float3(0),float3(float(1u<<lev)));
    uint visits=0, budget=MAX_VISITS*8;
    while(visits<budget && lev<=LEVELS && dda.t.x<exit)
    {
        // Root is a grid of 64-cell nodes; lower parents contain 2^3 children.
        int edge=1<<lev;
        int3 res=lev==LEVELS?int3((DIMS+uint3(edge-1))/uint(edge)):int3(2);
        if(any(dda.p<int3(0)) || any(dda.p>=res)) break;
        visits++; dda.Next();
        int3 child=nodeOrigin[lev]+dda.p*edge;
        if(gvdbActive(child,lev)) {
            if(lev==1) {
                float hitT;
                float3 leafTimes=dda.t;leafTimes.x+=GVDB_EPSILON;
                if(gvdbVoxelBrick(pos,dir,leafTimes,child,visits,budget,hitT))
                    return float4(hitT*CELL,float(visits),1,0);
                dda.Step();
            } else {
                // rayCast short stack: retain parent node origin and child exit.
                lev--; nodeOrigin[lev]=child;
                dda.t.x+=GVDB_EPSILON;
                tMax[lev]=dda.t.y-GVDB_EPSILON;
                dda.Prepare(float3(child),float3(float(1u<<lev)));
            }
        } else dda.Step();
        // Test bounds before indexing the stack (upstream tests them afterwards).
        while(true) {
            if(lev>LEVELS) break;
            bool leave=dda.t.x>tMax[lev] || any(dda.p<int3(0)) ||
                       (lev<LEVELS && any(dda.p>=int3(2)));
            if(!leave) break;
            lev++;
            if(lev<=LEVELS) dda.Prepare(float3(nodeOrigin[lev]),float3(float(1u<<lev)));
        }
    }
    bool exhausted=visits>=budget && lev<=LEVELS && dda.t.x<exit;
    return float4(min(dda.t.x,exit)*CELL,float(visits),0,exhausted?2:0);
}
