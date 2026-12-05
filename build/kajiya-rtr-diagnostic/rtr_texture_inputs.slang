#ifndef KAJIYA_RTR_TEXTURE_INPUTS
#define KAJIYA_RTR_TEXTURE_INPUTS
// Diagnostic material footprint bridge. Native raster_simple_ps uses SampleBias(-.5).
// Evaluate the perspective-correct triangle UV derivative analytically: compute
// shaders cannot use raster ddx/ddy, and a neighboring visibility sample may be
// a different surface. Derivatives are evaluated at this hit's barycentrics.
ExplicitGradientTextureSampler rtrPrimaryTextureSampler(uint2 pixel, uint2 dimensions)
{
    float2 dx=0.f,dy=0.f;
    HitInfo hit=HitInfo(gVBuffer[min(pixel,dimensions-1u)]);
    if (!hit.isValid()) return ExplicitGradientTextureSampler(dx,dy);
    TriangleHit tri=hit.getTriangleHit();
    StaticVertexData vertices[3];
    gScene.getVertexData(tri,vertices);
    float4x4 world=gScene.getWorldMatrix(tri.instanceID);
    float4 clips[3]; float2 screen[3];
    for(uint i=0u;i<3u;++i)
    {
        clips[i]=mul(gScene.camera.data.viewProjMat,mul(world,float4(vertices[i].position,1.f)));
        if(abs(clips[i].w)<1e-12f) return ExplicitGradientTextureSampler(dx,dy);
        screen[i]=clips[i].xy/clips[i].w*float2(dimensions)*float2(.5f,-.5f);
    }
    float2 e1=screen[1]-screen[0],e2=screen[2]-screen[0];
    float det=e1.x*e2.y-e1.y*e2.x;
    if(abs(det)<1e-12f) return ExplicitGradientTextureSampler(dx,dy);
    float3 bx=float3(e1.y-e2.y,e2.y,-e1.y)/det;
    float3 by=float3(e2.x-e1.x,-e2.x,e1.x)/det;
    float3 w=float3(clips[0].w,clips[1].w,clips[2].w);
    float3 bary=tri.getBarycentricWeights();
    // Affine lambda_i = perspective bary_i * w_i / sum(bary*w).
    float weightedW=dot(bary,w);
    if(abs(weightedW)<1e-12f) return ExplicitGradientTextureSampler(dx,dy);
    float invDenom=weightedW;
    float2 uv=vertices[0].texCrd*bary.x+vertices[1].texCrd*bary.y+vertices[2].texCrd*bary.z;
    float3 qx=bx/w,qy=by/w;
    dx=(vertices[0].texCrd*qx.x+vertices[1].texCrd*qx.y+vertices[2].texCrd*qx.z-uv*dot(qx,float3(1.f)))*invDenom;
    dy=(vertices[0].texCrd*qy.x+vertices[1].texCrd*qy.y+vertices[2].texCrd*qy.z-uv*dot(qy,float3(1.f)))*invDenom;
    // Scaling both gradients by 2^bias reproduces the native mip bias.
    dx*=.7071067811865475f; dy*=.7071067811865475f;
    if(!all(isfinite(dx))||!all(isfinite(dy))) {dx=0.f;dy=0.f;}
    return ExplicitGradientTextureSampler(dx,dy);
}
ExplicitGradientTextureSampler rtrPrimaryTextureSampler(ShadingData sd,uint2 dimensions)
{
    float4 c=mul(gScene.camera.data.viewProjMat,float4(sd.posW,1.f));
    float2 uv=c.xy/c.w*float2(.5f,-.5f)+.5f;
    uint2 pixel=uint2(clamp(uv*float2(dimensions),float2(0.f),float2(dimensions-1u)));
    return rtrPrimaryTextureSampler(pixel,dimensions);
}
// Native pixel cone deliberately uses inverse projection _11 / image height.
// Propagation first reaches A, then adds sqrt(A alpha)*.05 to the spread.
ExplicitRayConesLodTextureSampler rtrSecondaryTextureSampler(
    HitInfo hit,float3 rayDirection,float eyeToADistance,float AAlpha,float AToBDistance,
    uint2 dimensions,out float coneWidth)
{
    float spread=atan(2.f/max(1e-12f,abs(gScene.camera.data.projMat[0][0]))/float(dimensions.y));
    coneWidth=spread*eyeToADistance+(spread+sqrt(max(0.f,AAlpha))*.05f)*AToBDistance;
    TriangleHit tri=hit.getTriangleHit();
    VertexData vertex=gScene.getVertexDataRayCones(tri.instanceID,tri.primitiveIndex,tri.getBarycentricWeights());
    float incidence=max(1e-20f,abs(dot(normalize(rayDirection),vertex.faceNormalW)));
    float lod=vertex.coneTexLODValue+log2(max(1e-20f,abs(coneWidth))/incidence);
    if(!isfinite(lod)) lod=0.f;
    return ExplicitRayConesLodTextureSampler(lod);
}
#endif
