// Native kajiya ircache accessibility, old-sample validation and fresh reservoir update.
// Copyright (c) 2019 Embark Studios. MIT notice: external/kajiya/LICENSE-MIT.
// Included after Falcor's exact ProbeRayPayload / alpha-tested hit and lighting bridge.
// Native EMISSIVE_USED_AS_LIGHT ownership is membership, not the radiance at
// this UV (an active textured emitter may be black at the hit point).
bool kjIsSampledEmitter(HitInfo hit)
{
#if USE_EMISSIVE_LIGHTS
    if (gScene.lightCollection.getActiveTriangleCount() == 0u) return false;
    TriangleHit t = hit.getTriangleHit();
    uint triangleIndex = gScene.lightCollection.getTriangleIndex(t.instanceID, t.primitiveIndex);
    if (triangleIndex == 0xffffffffu) return false;
    return gScene.lightCollection.getActiveTriangleIndex(triangleIndex) != 0xffffffffu;
#else
    return false;
#endif
}

float3 kjSurfaceEmission(ShadingData sd, float3 frontEmission)
{
    if (sd.frontFacing) return finiteRadiance(frontEmission, 0u);
    // StandardMaterial gates emission on frontFacing. Recover only emission on
    // a temporary copy; never change the real face normal or shading hemisphere.
    ShadingData emissionSd = sd;
    emissionSd.frontFacing = true;
    let emissionMaterial = gScene.materials.getMaterialInstance(emissionSd, ExplicitLodTextureSampler(0.f));
    return finiteRadiance(emissionMaterial.getProperties(emissionSd).emission, 0u);
}

// Unlike WC/SH's outgoing-radiance consumer, Kajiya stores incident indirect
// irradiance. B owns emission AND emissive NEE on both lookup hit and miss.
float3 kjCacheLocal(ShadingData sd, inout SampleGenerator sg)
{
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    return finiteRadiance(kjSurfaceEmission(sd, material.getProperties(sd).emission) +
        evaluateAnalyticDirect(sd, material, true, sg) + evaluateEmissiveDirect(sd, material, true, sg), 0u);
}

float3 kjTrace(float4 entry,uint samplePayload,uint life)
{
    float3 direction=kjDirection(samplePayload);
    RayDesc ray; ray.Origin=entry.xyz; ray.Direction=direction; ray.TMin=0.f; ray.TMax=FLT_MAX;
    ProbeRayPayload payload={}; payload.hitT=-1.f;
    TraceRay(gScene.rtAccel,RAY_FLAG_NONE,0xff,0,rayTypeCount,0,ray,payload);
    if(payload.hitT<0.f) return evaluateProbeMiss(direction);
    ShadingData sd=loadTriangleSurface(HitInfo(payload.hit),direction);
    if(!validSurface(sd)) return 0.f;
    // Official gbuffer.rchit forces double-sided shading. Set only the local
    // material header before material construction so normal maps flip as well.
    // Preserve frontFacing/faceN for geometric hemisphere tests and ray offsets.
    sd.mtl.setDoubleSided(true);
    // Falcor Lambert scene bridge. No specular continuation; native MAX_PATH_LENGTH=1.
    let material=gScene.materials.getMaterialInstance(sd,ExplicitLodTextureSampler(0.f));
    let properties=material.getProperties(sd);
    // Replay direct-light samples from the saved payload only. Falcor's (pixel,
    // sampleNumber) API interleaves pixel coordinates; split a hash into 16-bit
    // coordinates rather than passing a full uint payload as one coordinate.
    uint directSeed=kjHash(samplePayload);
    SampleGenerator sg=SampleGenerator(uint2(directSeed & 0xffffu,directSeed >> 16u),kjHash(samplePayload ^ 0x9e3779b9u));
    // Training rays have native path_length+1: sampled emitters belong to NEE
    // at the preceding vertex. Unsampled/disabled emitters retain both sides.
    float3 emission = kjIsSampledEmitter(HitInfo(payload.hit)) ? float3(0.f) : kjSurfaceEmission(sd, properties.emission);
    float3 value=emission+evaluateAnalyticDirect(sd,material,true,sg)+evaluateEmissiveDirect(sd,material,true,sg);
    uint rng=kjHash(samplePayload>>4u); float3 feedback;
    kjLookup(entry.xyz,sd.posW,properties.guideNormal,1u+life/4u,true,rng,feedback);
    value+=properties.diffuseReflectionAlbedo*feedback;
    return finiteRadiance(value,1u);
}
float kjLimiter(float4 entry,uint payload)
{
    return lerp(.5f,1.f,smoothstep(-.1f,0.f,dot(kjDirection(payload),kjNormal(entry))));
}
[shader("raygeneration")]
void kajiyaAccessibility()
{
    uint d=DispatchRaysIndex().x;
    if(d>=gKjMeta.Load(0u)*16u)return;
    uint e=gKjActive[d/16u], i=e*64u+d%16u;
    if(gKjLife[e]>=12u || !kjUpdateSelected(e))return;
    float3 from=gKjSpatial[e].xyz, delta=gKjAux[i+32u].xyz-from;
    // Native segment is deliberately non-unit direction, t in [.001,.999].
    RayDesc ray; ray.Origin=from;ray.Direction=delta;ray.TMin=.001f;ray.TMax=.999f;
    ShadowRayPayload payload;payload.visible=false;
    TraceRay(gScene.rtAccel,RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH|RAY_FLAG_SKIP_CLOSEST_HIT_SHADER,0xff,1,rayTypeCount,1,ray,payload);
    if(!payload.visible) { KjReservoir r=kjReservoir(gKjAux[i]);r.M*=.8f;kjStoreReservoir(i,r); }
#if KAJIYA_DIAGNOSTICS
    InterlockedAdd(gKjStats[5],1u);
#endif
}
[shader("raygeneration")]
void kajiyaValidate()
{
    uint count=gKjValidationSamples;
    uint d=DispatchRaysIndex().x;if(d>=gKjMeta.Load(0u)*count)return;
    uint e=gKjActive[d/count];
    if(!kjUpdateSelected(e))return;
    uint samplePayload=kjSample(e,d%count,gKjFrame/gKjUpdateStride,count),i=e*64u+samplePayload%16u;
    KjReservoir r=kjReservoir(gKjAux[i]);
    if(r.M>0.f)
    {
        float4 oldEntry=gKjAux[i+32u];
        float3 a=kjTrace(oldEntry,r.payload,gKjLife[e])*kjLimiter(oldEntry,r.payload);
        float4 old=gKjAux[i+16u];
        // 0/0 means no change for black/black; preserve finite native limiting behavior.
        float3 dist=abs(a-old.rgb)/max(a+old.rgb,1e-20f);
        float invalidity=smoothstep(.1f,.5f,max(dist.r,max(dist.g,dist.b)));
        float limit=exp2(log2(30.f)*(1.f-invalidity));
        r.M=max(0.f,min(r.M,limit));
        kjStoreReservoir(i,r);gKjAux[i+16u]=float4(a,old.w);
        // Native ircache_validate: propagate invalidity to unvalidated directions.
        if(count<gKjFreshSamples && invalidity>0.f)
        {
            for(uint bit=16u/gKjFreshSamples;bit<16u/count;bit*=2u)
            {
                uint neighbor=i^bit;
                KjReservoir other=kjReservoir(gKjAux[neighbor]);
                other.M=max(0.f,min(other.M,limit));
                kjStoreReservoir(neighbor,other);
            }
        }
#if KAJIYA_DIAGNOSTICS
        InterlockedAdd(gKjStats[6],1u);
#endif
    }
}
[shader("raygeneration")]
void kajiyaTraceFresh()
{
    uint count=gKjFreshSamples;
    uint d=DispatchRaysIndex().x;if(d>=gKjMeta.Load(0u)*count)return;
    uint e=gKjActive[d/count];
    if(!kjUpdateSelected(e))return;
    uint samplePayload=kjSample(e,d%count,gKjFrame/gKjUpdateStride,count),i=e*64u+samplePayload%16u;
    float4 entry=gKjSpatial[e];
    float3 fresh=kjTrace(entry,samplePayload,gKjLife[e])*kjLimiter(entry,samplePayload);
    float freshLum=kjLuminance(fresh),sumWeight=freshLum,selectedLum=freshLum;
    float3 selected=fresh;bool selectedNew=true;
    KjReservoir r; r.payload=samplePayload;r.M=1.f;r.W=1.f;
    KjReservoir prev=kjReservoir(gKjAux[i]);
    uint rng=kjHash(kjHash(e)+gKjFrame);
    if(prev.M>0.f)
    {
        prev.M=min(prev.M,30.f);
        float3 old=gKjAux[i+16u].rgb;
        float lum=kjLuminance(old),weight=lum*prev.W*prev.M;
        sumWeight+=weight;r.M+=prev.M;
        if(weight/sumWeight>=kjRandom(rng)) { r.payload=prev.payload;selectedLum=lum;selected=old;selectedNew=false; }
    }
    r.W=sumWeight/max(1e-8f,r.M*selectedLum);
    kjStoreReservoir(i,r);gKjAux[i+16u]=float4(selected,r.W);
    if(selectedNew)gKjAux[i+32u]=entry;
#if KAJIYA_DIAGNOSTICS
    InterlockedAdd(gKjStats[7],1u);
#endif
}
