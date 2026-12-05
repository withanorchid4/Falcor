// Falcor bridge + original sparse path validation cadence (one per 2x2 half-res block).
[shader("compute")]
[numthreads(8,8,1)]
void kjRtrBridge(uint2 p:SV_DispatchThreadID){
    if(!krtInside(int2(p),gKrtDim))return;
    ShadingData sd;float4 packed=0.f;
    if(krtSurface(p,sd)){
        let m=gScene.materials.getMaterialInstance(sd,rtrPrimaryTextureSampler(p,gKrtDim),primaryMaterialHints());
        let v=m.getProperties(sd);
        packed=asfloat(uint4(krtPackColor(v.diffuseReflectionAlbedo),krtPackNormal(v.guideNormal),krtPackHalf2(float2(v.roughness,0.f)),krtPackRGB9E5(v.specularReflectance)));
    }
    gRtrPacked[p]=packed;
    if(all(p<gKrtHalfDim)){
        gRtrCandidate0[p]=gKrtCandidateRadiance[p];gRtrCandidate1[p]=gKrtCandidateHit[p];gRtrCandidate2[p]=gKrtCandidateNormal[p];
        gRtrRngOut[p]=krtHash3(uint3(p,gKrtFrame));gRtrInvalidity[p]=0.f;
    }
}
[shader("raygeneration")]
void kjRtrValidate(){
    using namespace KajiyaRTR;
    uint2 p=DispatchRaysIndex().xy*2u+krtPhase();
    if(!krtInside(int2(p),gKrtHalfDim)||!gRtrHistoryValid)return;
    uint2 hp=krtPixel(p);if(gKrtDepth[hp]==0.f){gRtrInvalidity[p]=1.f;return;}
    float3 origin=gRtrOriginHistory[p].xyz+get_prev_eye_position();
    float3 offset=gRtrRayHistory[p].xyz;
    if(dot(offset,offset)<1e-10f)return;
    uint rng=gRtrRngHistory[p];
    RayDesc ray;ray.Origin=origin;ray.Direction=normalize(offset);ray.TMin=0.f;ray.TMax=1e4f;
    float4 mat=gRtrPacked[hp];GbufferData g=GbufferDataPacked::from_uint4(asuint(mat)).unpack();
    g.roughness=max(g.roughness,RTR_ROUGHNESS_CLAMP);
    RtrTraceResult r=do_the_thing(p,g.normal,g.roughness,rng,ray);
    float3 old=max(0.f,gRtrRadianceHistory[p].xyz),now=max(0.f,r.total_radiance);
    float difference=length(abs(old-now)/max(1e-3f,old+now));float invalidity=smoothstep(.1f,.5f,difference/sqrt(3.f));
    Reservoir1spp reservoir=Reservoir1spp::from_raw(gRtrReservoirHistory[p]);reservoir.M*=1.f-invalidity;
    gRtrReservoirHistory[p]=reservoir.as_raw();gRtrRadianceHistory[p]=float4(now,gRtrRadianceHistory[p].a);gRtrInvalidity[p]=invalidity;
    // Original validation shares the result with three nearby reservoir cells.
    const uint2 phases[4]={uint2(1,1),uint2(1,0),uint2(0,0),uint2(0,1)};
    for(uint i=1;i<=3;++i){
        uint2 q=DispatchRaysIndex().xy*2u+phases[(gKrtFrame+i)&3u];if(!krtInside(int2(q),gKrtHalfDim))continue;
        float4 prev=gRtrRadianceHistory[q];float difference2=length(abs(max(0.f,prev.rgb)-old)/max(1e-8f,max(0.f,prev.rgb)+old));
        if(difference2<.2f)gRtrRadianceHistory[q]=float4(now,prev.a);
        Reservoir1spp rr=Reservoir1spp::from_raw(gRtrReservoirHistory[q]);rr.M*=1.f-invalidity;gRtrReservoirHistory[q]=rr.as_raw();gRtrInvalidity[q]=invalidity;
    }
}
[shader("raygeneration")]
void kjRtrSpecularLighting(){
    uint2 p=DispatchRaysIndex().xy;
    if(!krtInside(int2(p),gKrtDim)||gKrtDepth[p]==0.f)return;
#if USE_EMISSIVE_LIGHTS
    ShadingData sd;if(!krtSurface(p,sd))return;
    SampleGenerator sg=SampleGenerator(p,gKrtFrame);
    // Keep Falcor's light ownership, PDF and robust visibility endpoints, while
    // evaluating the same clamped GGX interface as native RTR. Falcor's delta
    // material.eval returns zero and would lose sampled-emitter reflections.
    EmissiveUniformSampler emissiveSampler={};TriangleLightSample light;
    if(!emissiveSampler.sampleLight(sd.posW,sd.getOrientedFaceNormal(),true,sg,light))return;
    light.Le=finiteRadiance(light.Le,1u);
    if(isinf(light.pdf)&&light.pdf>0.f)return;
    if(!isfinite(light.pdf)||!all(isfinite(light.dir))){rejectNonFinite(1u);return;}
    if(light.pdf<=0.f||dot(sd.getOrientedFaceNormal(),light.dir)<=kMinCosTheta)return;
    float3 lightPosition=computeRayOrigin(light.posW,light.normalW);
    float3 origin=computeRayOrigin(sd.posW,dot(sd.faceN,lightPosition-sd.posW)>=0.f?sd.faceN:-sd.faceN);
    float3 toLight=lightPosition-origin;float distance=length(toLight);
    if(!(distance>0.f)||!isfinite(distance))return;
    if(!traceShadow(origin,toLight/distance,distance))return;
    using namespace KajiyaRTR;
    GbufferData g=GbufferDataPacked::from_uint4(asuint(gRtrPacked[p])).unpack();
    SpecularBrdf brdf;brdf.albedo=g.specular_f0;brdf.roughness=max(g.roughness,RTR_ROUGHNESS_CLAMP);
    float3x3 basis=build_orthonormal_basis(g.normal);
    float3 wo=rtrFoldedWo(mul(-primaryRayDirection(p),basis));
    float3 wi=mul(light.dir,basis);
    float3 brdfCosine=brdf.evaluate(wo,wi).value*max(0.f,wi.z);
    float3 radiance=finiteRadiance(brdfCosine*(light.Le/light.pdf),1u);
    SpecularBrdfEnergyPreservation lut=SpecularBrdfEnergyPreservation::from_brdf_ndotv(brdf,wo.z);
    // Sampled emitters are suppressed at B. With primary FG using analytic-only
    // direct lighting, A must explicitly own its diffuse emissive contribution.
    // This is direct light: keep it out of the gathered-indirect channels.
    bool usesExternalDirect=bool(HAS_DIRECT_LIGHTING)&&gUseRTXDI&&!gFinalGather;
    if(!gIndirectOnly&&!usesExternalDirect){
        float3 diffuseNEE=g.albedo*(max(0.f,wi.z)/M_PI)*(light.Le/light.pdf)*lut.preintegrated_transmission_fraction;
        gOutputColor[p]+=float4(diffuseNEE,0.f);
#if OUTPUT_UNFILTEREDCOLOR
        gUnfilteredColor[p]+=float4(diffuseNEE,0.f);
#endif
    }
    gRtrResolved[p]+=radiance*lut.preintegrated_reflection_mult/max(1e-6f,lut.preintegrated_reflection);
#endif
}
[shader("compute")]
[numthreads(8,8,1)]
void kjRtrComposite(uint2 p:SV_DispatchThreadID){
    if(!krtInside(int2(p),gKrtDim)||gKrtDepth[p]==0.f)return;
    using namespace KajiyaRTR;
    GbufferData g=GbufferDataPacked::from_uint4(asuint(gRtrPacked[p])).unpack();
    float3 v=-primaryRayDirection(p);SpecularBrdf brdf;brdf.albedo=g.specular_f0;brdf.roughness=max(g.roughness,RTR_ROUGHNESS_CLAMP);
    float3 wo=rtrFoldedWo(mul(v,build_orthonormal_basis(g.normal)));
    SpecularBrdfEnergyPreservation lut=SpecularBrdfEnergyPreservation::from_brdf_ndotv(brdf,wo.z);
#if OUTPUT_SPECULARRADIANCEHITDIST
    uint nonfinite=(!all(isfinite(gRtrCleaned[p]))?1u:0u)|(!all(isfinite(gRtrResolveInput[p].rgb))?2u:0u)|(!all(isfinite(gRtrCleanupInput[p]))?4u:0u);
    gSpecularRadianceHitDist[p]=float4(gRtrCleaned[p],float(nonfinite));
#endif
#if OUTPUT_SPECULARREFLECTANCE
    gSpecularReflectance[p]=float4(gRtrResolveInput[p].rgb,0.f);
#endif
#if OUTPUT_DIFFUSERADIANCEHITDIST
    gDiffuseRadianceHitDist[p]=gRtrCleanupInput[p];
#endif
    float3 reflected=finiteRadiance(max(0.f,gRtrCleaned[p].rgb)*lut.preintegrated_reflection,3u)*gIntensity;
    // Match native light_gbuffer: the specular interface also attenuates the
    // underlying diffuse GI. Analytic direct light already evaluates the full
    // Falcor BSDF in the primary render and must not be added a second time.
    float3 diffuse=gKrtSpatialFiltered[p].xyz*krtUnpackColor(asuint(gKrtPackedNormal[p].x))*gIntensity;
    float3 layeredDiffuse=diffuse*lut.preintegrated_transmission_fraction;
    gOutputColor[p]+=float4(reflected+layeredDiffuse-diffuse,0.f);
#if OUTPUT_GATHER_SPECULAR
    gOutputGatherSpecular[p]=float4(reflected,1.f);
#endif
#if OUTPUT_GATHER_DIFFUSE
    gOutputGatherDiffuse[p]=float4(layeredDiffuse,1.f);
#endif
#if OUTPUT_INDIRECT
    gOutputIndirect[p]=float4(layeredDiffuse+reflected,1.f);
#endif
}
