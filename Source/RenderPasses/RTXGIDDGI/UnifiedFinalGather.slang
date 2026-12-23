// Camera-side B-hit contract. Included after the scene/material/cache helpers;
// deliberately imports no material modules (keep material specialization intact).
static const uint kFgOutgoingRadiance = 0u;
static const uint kFgIncidentIndirect = 1u;
static const uint kFgDiffuseIrradiance = 2u;

struct FinalGatherCacheResult
{
    float3 value;
    bool valid; // Backend acceptance, NOT nonzero energy or a confidence weight.
    uint representation;
};

FinalGatherCacheResult fgCacheMiss()
{
    FinalGatherCacheResult result = {};
    return result;
}

FinalGatherCacheResult fgCacheValue(float3 value, uint representation)
{
    FinalGatherCacheResult result;
    result.value = value;
    result.valid = true; // Valid black must not trigger a local fallback.
    result.representation = representation;
    return result;
}

// Only compose accepted values. Rejected lookups are handled by backend policy.
// Keep sanitization/clamping at the original call sites, not in this unit adapter.
float3 fgComposeRadiance(FinalGatherCacheResult cached, float3 local, float3 albedo)
{
    if (cached.representation == kFgOutgoingRadiance) return cached.value;
    if (cached.representation == kFgDiffuseIrradiance) return local + albedo * cached.value / M_PI;
    return local + albedo * cached.value; // Kajiya's cosine-integrated indirect (already /pi).
}

#if COMMON_CACHE_GATHER && (SHARC_CACHE || LUMEN_WORLD_CACHE || KAJIYA_CACHE || AMD_GI12_CACHE)
// Screen-only consumer at B. Native training/resolve and their clamp policies
// are independent of this opt-in policy. WC/SH store outgoing radiance, with
// local light excluded when CACHE_INDIRECT_ONLY is active.
float3 commonCacheLocal(ShadingData sd, inout SampleGenerator sg)
{
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    return finiteRadiance(finiteRadiance(material.getProperties(sd).emission, 0u) +
        evaluateAnalyticDirect(sd, material, true, sg, 2u), 0u);
}

FinalGatherCacheResult commonCacheLookup(float3 queryOrigin, ShadingData sd)
{
    float3 cached;
#if AMD_GI12_CACHE
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    let properties = material.getProperties(sd);
    // Emission must not be enlarged by the cache footprint. Native values are
    // outgoing BRDF-weighted radiance; never multiply by B's albedo a second time.
    amdGI12Count(0u); // eligible after material-facing policy
    if (any(properties.emission > 0.f)) { amdGI12Count(1u); amdGI12Count(6u); return fgCacheMiss(); }
    float3 segment = sd.posW-queryOrigin;
    float segmentLength = length(segment);
    if (segmentLength <= 0.f) { amdGI12Count(2u); amdGI12Count(6u); return fgCacheMiss(); }
    HashGridCache_Data query;
    query.eye_position = gScene.camera.getPosition(); query.hit_position = sd.posW;
    query.direction = segment/segmentLength; query.hit_distance = segmentLength;
    uint tile;
    uint cell = HashGridCache_FindCell(query,tile);
    if (cell == kGI1_InvalidId) { amdGI12Count(3u); amdGI12Count(6u); return fgCacheMiss(); }
    float4 direct, indirect;
    HashGridCache_FilteredRadianceDirect(cell,false,direct);
    HashGridCache_FilteredRadianceIndirect(cell,false,indirect);
    if (direct.w <= 0.f) { amdGI12Count(4u); amdGI12Count(6u); return fgCacheMiss(); }
    amdGI12Count(5u);
    if(indirect.w>0.f && any(indirect.xyz>0.f)) amdGI12Count(7u);
    return fgCacheValue(finiteRadiance(direct.xyz/max(direct.w,1.f)+indirect.xyz/max(indirect.w,1.f),0u), kFgOutgoingRadiance);
#elif KAJIYA_CACHE
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    let properties = material.getProperties(sd);
    // Cache lookup uses its own RNG; local lighting consumes analytic then emissive samples.
    uint rng = kjHash(asuint(sd.posW.x) ^ kjHash(asuint(sd.posW.y)) ^ kjHash(asuint(sd.posW.z)) ^ gKjFrame);
    bool hit = kjLookup(queryOrigin, sd.posW, properties.guideNormal, 1u, false, rng, cached);
    if (hit) return fgCacheValue(cached, kFgIncidentIndirect);
    return fgCacheMiss();
#elif SHARC_CACHE
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    let properties = material.getProperties(sd);
    // Raw SDK validity/demodulation only: no segment, footprint or weight gate.
    // Addressing normals must match each native producer (SharcTrace.slang),
    // independently of the shading normal used for lighting/hemispheres.
    bool hit = sharcLookup(sharcHit(sd.posW, sd.getOrientedFaceNormal(), properties.diffuseReflectionAlbedo), cached);
#else
    // WC normal-bin addressing matches LumenWorldCacheTrace.slang, even on
    // normal-mapped surfaces. Deliberately bypass the optional spatial filter.
    bool hit = wcLookupValid(sd.posW, sd.getOrientedFaceNormal(), cached);
#endif
#if !AMD_GI12_CACHE && !KAJIYA_CACHE
    if (hit) return fgCacheValue(cached, kFgOutgoingRadiance);
    return fgCacheMiss();
#endif
}

float3 commonCacheConsume(float3 queryOrigin, ShadingData sd, float segmentLength, inout SampleGenerator sg)
{
#if KAJIYA_CACHE
    sd.mtl.setDoubleSided(true);
#else
    if (!sd.frontFacing && !sd.mtl.isDoubleSided()) return float3(0.f);
#endif
#if LUMEN_WORLD_CACHE
    fgCountRay(7u);
#endif
    FinalGatherCacheResult cached = commonCacheLookup(queryOrigin, sd);
#if LUMEN_WORLD_CACHE
    if (!cached.valid) fgCountRay(9u);
#if CACHE_INDIRECT_ONLY
    fgCountRay(8u);
#else
    if (!cached.valid) return 0.f;
#endif
#endif
#if KAJIYA_CACHE
    // Preserve lookup RNG independence and local NEE ordering, including on miss.
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    let properties = material.getProperties(sd);
    float3 local = kjCacheLocal(sd, sg);
    if (cached.valid) return finiteRadiance(fgComposeRadiance(cached, local, properties.diffuseReflectionAlbedo), 0u);
    return local;
#else
    // The cache already includes B's albedo. Add local light exactly once,
    // including on a miss. Sky and light reached by continuation stay cached.
#if CACHE_INDIRECT_ONLY && (LUMEN_WORLD_CACHE || SHARC_CACHE)
    return finiteRadiance(commonCacheLocal(sd, sg) + (cached.valid ? cached.value : float3(0.f)), 0u);
#else
    if (cached.valid) return finiteRadiance(cached.value, 0u);
    return commonCacheLocal(sd, sg);
#endif
#endif
}
#endif

// Shared comparison seam: exactly one visible A->B segment. B emits and receives
// local direct lighting only. No previous GI feedback or cache lookup is legal here.
float3 comparisonHitRadiance(ShadingData sd, inout SampleGenerator sg)
{
    if (!sd.frontFacing && !sd.mtl.isDoubleSided()) return float3(0.f);
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    float3 result = finiteRadiance(material.getProperties(sd).emission, 0u);
    result += evaluateAnalyticDirect(sd, material, false, sg, 2u);
    result += evaluateEmissiveDirect(sd, material, false, sg, 2u);
#if USE_ENV_LIGHT
    EnvMapSample light;
    if (gEnvMapSampler.sample(sampleNext2D(sg), light) && light.pdf > 0.f && isfinite(light.pdf) && all(isfinite(light.dir)))
    {
        if (dot(sd.getOrientedFaceNormal(), light.dir) > kMinCosTheta)
        {
            float3 origin = computeRayOrigin(sd.posW, dot(sd.faceN, light.dir) >= 0.f ? sd.faceN : -sd.faceN);
            if (traceShadow(origin, light.dir, FLT_MAX, 2u))
                result += evaluateBRDFCosine(sd, material, light.dir, false, sg) * evaluateSafeEnvironment(light.dir) / light.pdf;
        }
    }
#endif
    result += comparisonDeltaDirect(sd, sg, 5u, 0u);
    return finiteRadiance(result, 3u);
}

#if LUMEN_WORLD_CACHE && (WC_NEAR_HIT || WC_ADAPTIVE) && COMMON_CACHE_GATHER
// The query and the cache units are shared. Only the decision to evaluate
// direct light at B and the local BRDF differ between the two lobes.
float3 worldCacheHitRadiance(ShadingData sd, float segmentLength, bool reflection, inout SampleGenerator sg)
{
    if (!sd.frontFacing && !sd.mtl.isDoubleSided()) return 0.f;
    float3 normal = sd.getOrientedFaceNormal();
    uint slot = WC_INVALID;
    bool mixed = false;
#if FG_WC_VIEW
    if (gWCFilter != 0u) slot = wcLookupSlot(wcJitterPosition(sd.posW, normal, sampleNext2D(sg)), normal, mixed);
#endif
    if (slot == WC_INVALID) slot = wcLookupSlot(sd.posW, normal, mixed);
    fgCountRay(7u);
    if (slot == WC_INVALID) fgCountRay(9u);

    // Matches DiffuseHitLightingMode. The adaptive mixed-cell correction
    // remains a separate opt-in for ambiguous cells.
    bool shade = gWCMixedHitCorrection && mixed && segmentLength <= gWCMinCell;
#if WC_NEAR_HIT
    shade = shade || gDiffuseHitLightingMode == 2u ||
        (gDiffuseHitLightingMode == 1u && segmentLength <= gWCNearHitDistance);
#endif
    if (reflection) shade = gReflectionHitLighting;
    if (!shade)
    {
        if (slot == WC_INVALID) return 0.f;
        float3 cached = wcLoadLighting(slot);
#if CACHE_INDIRECT_ONLY
        // With indirect-only storage the auxiliary channel holds direct light.
        cached += gWCIndirectLighting[slot].rgb / gWCCachePreExposure;
#endif
        return finiteRadiance(cached, 0u);
    }

    if (!reflection) fgCountRay(8u);
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    let props = material.getProperties(sd);
    float3 hit = props.emission + evaluateAnalyticDirect(sd, material, !reflection, sg, 2u);
    if (slot != WC_INVALID)
    {
#if CACHE_INDIRECT_ONLY
        hit += wcLoadLighting(slot);
#elif FG_WC_VIEW
        // Matched views store E/pi, so apply B's response exactly once.
        hit += (props.diffuseReflectionAlbedo + 0.45f * props.specularReflectance) * gWCIndirectLighting[slot].rgb / gWCCachePreExposure;
#else
        hit += gWCIndirectLighting[slot].rgb / gWCCachePreExposure;
#endif
    }
    return finiteRadiance(hit, 0u);
}
#endif

// Returns B's outgoing radiance before A's sampled BSDF weight. Legacy native
// SHaRC may continue a path internally; do not replace it with a raw cache lookup.
float3 finalGatherHitRadiance(float3 queryOrigin, ShadingData sd, float3 incidentDirection,
    float segmentLength, float3 primaryWeight, uint lobeType, DDGIVolumeDescGPU volume,
    inout SampleGenerator sg)
{
#if FG_FIXED_DEPTH
    return comparisonHitRadiance(sd, sg);
#else
    float3 radiance = float3(0.f);
#if LUMEN_WORLD_CACHE && (WC_NEAR_HIT || WC_ADAPTIVE) && COMMON_CACHE_GATHER
        bool reflection = FG_TRADITIONAL_REFLECTIONS &&
            (lobeType & ((uint)LobeType::SpecularReflection | (uint)LobeType::DeltaReflection)) != 0u;
        radiance = worldCacheHitRadiance(sd, segmentLength, reflection, sg);
#elif COMMON_CACHE_GATHER && (SHARC_CACHE || LUMEN_WORLD_CACHE || KAJIYA_CACHE || AMD_GI12_CACHE)
        radiance = commonCacheConsume(queryOrigin, sd, segmentLength, sg);
#elif SHARC_CACHE
        radiance = sharcQueryPath(sd, segmentLength, primaryWeight, sg);
#elif LUMEN_WORLD_CACHE
        if (!sd.frontFacing && !sd.mtl.isDoubleSided()) return float3(0.f);
        bool cacheValid;
        if (gWCFilter != 0u) cacheValid = wcLookupFiltered(sd.posW, sd.getOrientedFaceNormal(), sampleNext2D(sg), radiance);
        else cacheValid = wcLookupValid(sd.posW, sd.getOrientedFaceNormal(), radiance);
        if (!cacheValid || CACHE_INDIRECT_ONLY)
        {
            let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
            if (!cacheValid) radiance = float3(0.f);
            radiance += wcClampRadiance(finiteRadiance(material.getProperties(sd).emission, 0u) + evaluateAnalyticDirect(sd, material, true, sg, 2u));
        }
#else
        bool cached = false;
#if FG_USE_CACHES
        // Caches hold diffuse outgoing radiance; glossy lobes keep exact shading.
        uint cacheSource = 3u;
        if ((lobeType & (uint)LobeType::DiffuseReflection) != 0 && (sd.frontFacing || sd.mtl.isDoubleSided()))
        {
#if FINAL_GATHER_SCREEN_CACHE
            if (screenCacheLookup(sd, radiance)) { cached = true; cacheSource = 1u; }
#endif
#if FG_USE_WRC
            if (!cached && wrcLookup(sd.posW, sd.getOrientedFaceNormal(), radiance))
            {
                cached = true;
                cacheSource = 2u;
                // WRC entries follow the DDGI probe estimator, which excludes the
                // hit's own emission. Add it here, as the shading fallback does.
                if (sd.mtl.isEmissive())
                {
                    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
                    radiance += finiteRadiance(material.getProperties(sd).emission, 0u);
                }
            }
#endif
        }
        InterlockedAdd(gFgCacheCounters[0], 1u);
        InterlockedAdd(gFgCacheCounters[cacheSource], 1u);
#endif
        if (!cached)
        {
            let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
            let properties = material.getProperties(sd);
            radiance = finiteRadiance(properties.emission, 0u) + evaluateDirect(sd, material, false, sg);
#if KAJIYA_RTDGI && !FG_COMMON_LIGHTING
            float3 queryNormal = properties.guideNormal;
#else
            float3 queryNormal = sd.getOrientedFaceNormal();
#endif
            FinalGatherCacheResult irradiance = fgCacheValue(
                queryIrradiance(sd.posW, queryNormal, incidentDirection, volume), kFgDiffuseIrradiance);
            radiance = fgComposeRadiance(irradiance, radiance, finiteRadiance(properties.diffuseReflectionAlbedo, 0u));
        }
#endif
    return radiance;
#endif
}

// Shared diffuse B-hit entry for both mature gathers. Cache policies and unit
// adapters are exactly those used by Traditional's finalGatherHitRadiance.
float3 commonGatherHitRadiance(float3 origin, ShadingData sd, float3 direction, float distance, inout SampleGenerator sg)
{
    DDGIVolumeDescGPU volume = (DDGIVolumeDescGPU)0;
#if !FG_FIXED_DEPTH && !LUMEN_WORLD_CACHE && !SHARC_CACHE && !KAJIYA_CACHE && !AMD_GI12_CACHE
    volume = UnpackDDGIVolumeDescGPU(DDGIVolumes[0]);
#endif
    return finalGatherHitRadiance(origin, sd, direction, distance, float3(1.f),
        (uint)LobeType::DiffuseReflection, volume, sg);
}
