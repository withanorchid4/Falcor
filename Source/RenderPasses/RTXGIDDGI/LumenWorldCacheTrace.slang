// World Cache training only. Final Gather and other backends keep their own sampling.
float3 wcSkyRadiance(float3 direction)
{
#if USE_ENV_LIGHT
    return gWCSkyCube.SampleLevel(gWCSkySampler,gScene.envMap.toLocal(direction),0.f).rgb*gScene.envMap.getIntensity();
#else
    return float3(0.f);
#endif
}
float3 wcCosineDirection(float3 n, float2 random)
{
    float2 a = 2.f * random - 1.f;
    float radius, angle;
    if (a.x == 0.f && a.y == 0.f) { radius = 0.f; angle = 0.f; }
    else if (abs(a.x) > abs(a.y)) { radius = a.x; angle = (M_PI/4.f) * (a.y/a.x); }
    else { radius = a.y; angle = M_PI/2.f - (M_PI/4.f) * (a.x/a.y); }
    float2 disk = radius * float2(cos(angle), sin(angle));
    float signZ=n.z>=0.f?1.f:-1.f;
    float basisA=-1.f/(signZ+n.z), b=n.x*n.y*basisA;
    float3 t=float3(1.f+signZ*basisA*n.x*n.x,signZ*b,-signZ*n.x);
    float3 bitangent=float3(b,signZ+basisA*n.y*n.y,-n.y);
    return t*disk.x + bitangent*disk.y + n*sqrt(max(0.f,1.f-dot(disk,disk)));
}
RayDesc wcUnpackRay(uint4 packed)
{
    RayDesc r;
    r.Origin = wcRayOrigin(packed); r.Direction = wcUnpackDirection(packed.w);
    r.TMin = 0.f; r.TMax = gWCTraceDistance;
    return r;
}
#if WC_COMPUTE_STAGE
// Bounded visible GGX normals (spherical caps), matching Lumen's first
// GBuffer ray. The material interface exposes a single isotropic roughness.
float3 wcReflectionDirection(float3 n, float3 incident, float roughness, float2 u)
{
    float3 t, b;
    branchlessONB(n, t, b);
    float3 v = float3(dot(-incident, t), dot(-incident, b), dot(-incident, n));
    float alpha = roughness * roughness;
    float3 stretched = normalize(float3(alpha * v.xy, v.z));
    float s2 = sqr(1.f + length(v.xy));
    float k = s2 * (1.f - sqr(alpha)) / (s2 + sqr(alpha * v.z));
    float z = lerp(1.f, -k * stretched.z, u.y);
    float phi = 2.f * M_PI * u.x;
    float2 xy = sqrt(saturate(1.f - z * z)) * float2(cos(phi), sin(phi));
    float3 h = normalize(float3(alpha * (xy + stretched.xy), max(0.f, z + stretched.z)));
    return reflect(incident, t * h.x + b * h.y + n * h.z);
}

float3 wcFirstDirection(float3 n, float3 incident, float roughness, float3 diffuse, float3 f0, float3 u)
{
    // SponzaDefault uses UE's blendable GBuffer with legacy energy conservation
    // off: specular energy is F0 and the diffuse preservation factor is 1.
    roughness = clamp(roughness, .01f, 1.f);
    float fade = gWCSpecular ? reflectionFade(roughness) : 0.f;
    if (fade > 0.f)
    {
        float3 luminanceWeights = float3(.2126f, .7152f, .0722f);
        float specularWeight = dot(f0, luminanceWeights);
        float reflectionWeight = specularWeight * fade;
        float diffuseWeight = dot(diffuse, luminanceWeights) + specularWeight * (1.f - fade);
        // This ray only selects cache vertices. There is no first-vertex
        // throughput or inverse selection probability in the cache update.
        if (u.z * (reflectionWeight + diffuseWeight) < reflectionWeight)
            return wcReflectionDirection(n, incident, roughness, u.xy);
    }
    return wcCosineDirection(n, u.xy);
}

float wcPointEnergyEstimate(float distanceSquared,float3 intensity)
{
    float window=saturate(1.f-distanceSquared*distanceSquared/256.f);
    return dot(intensity,float3(.2126f,.7152f,.0722f))*window*window/(max(distanceSquared,1.f)*M_PI);
}
[numthreads(64,1,1)]
void buildWorldCacheLightGrid(uint3 dispatch : SV_DispatchThreadID)
{
    uint index=dispatch.x;
    if(index>=16u*16u*16u*8u) return;
    uint level=index/(16u*16u*16u), c=index%(16u*16u*16u);
    uint3 cell=uint3(c%16u,(c/16u)%16u,c/256u);
    float extent=16.f*exp2(float(level));
    float cellWidth=2.f*extent/16.f;
    float3 lo=gWCLightGridOrigin-extent+float3(cell)*cellWidth;
    float3 hi=lo+cellWidth;
    uint used=0u;
    for(uint l=0;l<gScene.getLightCount();++l)
    {
        let light=gScene.getLight(l);
        if(light.type==uint(LightType::Directional) || light.type==uint(LightType::Distant)) continue;
        // Falcor's shared point model has a 4m finite influence window.
        // Other analytic types lack an influence radius: retain conservatively.
        if(light.type==uint(LightType::Point) && light.cosOpeningAngle<=-1.f)
        {
            float3 delta=max(max(lo-light.posW,light.posW-hi),float3(0.f));
            float distanceSquared=dot(delta,delta);
            if(distanceSquared>16.f || wcPointEnergyEstimate(distanceSquared,light.intensity)<(.001f/.18f)/gWCViewPreExposure) continue;
        }
        if(used<128u) gWCLightGridIndices[index*128u+used]=l;
        ++used;
    }
    gWCLightGridCount[index]=min(used,128u);
}
[numthreads(8,8,1)]
void generateWorldCachePaths(uint3 dispatch : SV_DispatchThreadID)
{
    uint2 path = dispatch.xy;
    if(any(path>=gWCPathDim)) return;
    for (uint i=0;i<gWCMaxVertices;++i) gWCSortKey[wcVertexCoord(path,i)] = 65535u;
    gWCLastVertex[path] = WC_INVALID;
    // Tile proposal is independent of every path/lighting random dimension.
    float2 tileRandom = gWCBlueNoise.Load(int3(path.x & 127u,(gWCFrame & 63u)*128u+(path.y & 127u),0)).rg;
    uint2 pixel = min(path*gWCDownsample + min(uint2(tileRandom*gWCDownsample),gWCDownsample-1u),gFrameDim-1u);
    uint2 coord = wcVertexCoord(path,0u);
    gWCHitRay[coord] = uint4(0xffffffffu,0xffffffffu,0xffffffffu,0u);
#if WC_SPLIT_VIEW
    float3 eye, incident;
    HitInfo hit = wcSplitPrimary(pixel,eye,incident);
#else
    HitInfo hit = HitInfo(gVBuffer[pixel]);
    float3 incident = primaryRayDirection(pixel);
#endif
    if (!hit.isValid()) return;
    ShadingData sd = loadTriangleSurface(hit,incident);
    if (!validSurface(sd)) return;
    let material = gScene.materials.getMaterialInstance(sd,ExplicitLodTextureSampler(0.f));
    let properties = material.getProperties(sd);
    float3 direction = wcFirstDirection(properties.guideNormal, incident, properties.roughness,
        properties.diffuseReflectionAlbedo, properties.specularReflectance, wcRandom16(path, 0u, 0u));
    float3 origin = wcBiasedOrigin(sd.posW,properties.guideNormal,direction,float2(.005f,.0025f));
    gWCHitRay[coord] = wcPackRay(origin,direction);
}
#endif
#if !WC_COMPUTE_STAGE
[shader("raygeneration")]
void updateWorldCache()
{
    uint2 path = DispatchRaysIndex().xy;
    uint4 packed = gWCHitRay[wcVertexCoord(path,0u)];
    if (packed.x == 0xffffffffu) return;
    for (uint i=0;i<gWCMaxVertices;++i)
    {
        RayDesc ray = wcUnpackRay(packed);
        ProbeRayPayload payload = {}; payload.hitT = -1.f;
        TraceRay(gScene.rtAccel,RAY_FLAG_NONE,0xff,0,rayTypeCount,0,ray,payload);
        if (payload.hitT < 0.f)
        {
            if (i>0u) gWCContinuation[wcVertexCoord(path,i-1u)] = wcSkyRadiance(ray.Direction)*gWCViewPreExposure;
            break;
        }
        ShadingData sd = loadTriangleSurface(HitInfo(payload.hit),ray.Direction);
        if (!validSurface(sd) || (!sd.frontFacing && !sd.mtl.isDoubleSided())) break;
        let material = gScene.materials.getMaterialInstance(sd,ExplicitLodTextureSampler(0.f));
        let properties = material.getProperties(sd);
        uint2 coord = wcVertexCoord(path,i);
        float3 normal = sd.getOrientedFaceNormal();
        gWCHitT[coord] = payload.hitT;
        gWCHitRay[coord] = packed;
        WCKey key = wcKey(sd.posW,normal);
        uint flags;
        uint entry = wcFindSlot(key,true,flags);
        gWCEntry[coord] = entry;
#if WC_ADAPTIVE
        uint childFlags;
        uint child = wcRefinedSlot(uint(key),flags,sd.posW,true,childFlags);
        // Continue training new cells but never consume them as a next vertex yet.
        gWCChildEntry[coord] = (childFlags & kWCReady) != 0u ? child : (child | kWCUnready);
#endif
#if FG_WC_VIEW
        // UE's World Cache treats secondary surfaces as fully rough, including
        // metals. The camera's diffuse-only mode still sees the same cache.
        gWCAlbedo[coord] = properties.diffuseReflectionAlbedo + 0.45f * properties.specularReflectance;
#else
        gWCAlbedo[coord] = properties.diffuseReflectionAlbedo;
#endif
        gWCNormal[coord] = wcPackDirection(properties.guideNormal);
        gWCEmissive[coord] = properties.emission*gWCViewPreExposure;
        gWCContinuation[coord] = float3(0.f);
#if WC_ADAPTIVE
        // The unsorted material pass only reserves 0xffff for an invalid vertex.
        // Keep oct8 geometry normals here; normal maps should not force subdivisions.
        uint oct = wcPackDirection(normal);
        gWCSortKey[coord] = min(((oct >> 8) & 255u) | ((oct >> 16) & 0xff00u), 65534u);
#else
        gWCSortKey[coord] = 0u;
#endif
        float3 direction = wcCosineDirection(normal,wcRandom16(path,i,4u).xy);
        packed = wcPackRay(wcBiasedOrigin(sd.posW,normal,direction,float2(.001f,.0005f)),direction);
        bool nextMaterial = i+1u<gWCMaxVertices && wcRandom16(path,i,3u).x<gWCContinueProbability;
        if (!nextMaterial)
        {
            if (gWCBounces>gWCMaxVertices) { gWCLastRay[path]=packed; gWCLastVertex[path]=i; }
            break;
        }
        gWCHitRay[wcVertexCoord(path,i+1u)] = packed;
    }
}
#endif
#if WC_COMPUTE_STAGE
float3 wcDirectIrradiance(float3 position, float3 normal, uint2 coord);
[numthreads(8,8,1)]
void traceWorldCacheLastBounce(uint3 dispatch : SV_DispatchThreadID)
{
    uint2 path = dispatch.xy;
    if(any(path>=gWCPathDim)) return;
    uint i = gWCLastVertex[path];
    if (i==WC_INVALID) return;
    RayDesc ray = wcUnpackRay(gWCLastRay[path]);
    SceneRayQuery<0> query;
    float hitT;
    HitInfo hit=query.traceRay(Ray(ray.Origin,ray.Direction,0.f,ray.TMax),hitT);
    float3 value=float3(0.f);
    if (!hit.isValid()) value=wcSkyRadiance(ray.Direction);
    else
    {
        ShadingData sd=loadTriangleSurface(hit,ray.Direction);
        if (validSurface(sd) && (sd.frontFacing || sd.mtl.isDoubleSided()))
        {
            value=wcLookup(sd.posW,sd.getOrientedFaceNormal());
#if CACHE_INDIRECT_ONLY
            // This terminal hit has no material vertex in the backprop buffer.
            // Restore its local term here, using the same light sampler as the other hits.
            let material = gScene.materials.getMaterialInstance(sd,ExplicitLodTextureSampler(0.f));
            let properties = material.getProperties(sd);
            float3 irradiance = wcDirectIrradiance(sd.posW, properties.guideNormal, wcVertexCoord(path,gWCMaxVertices));
            value += properties.emission + properties.diffuseReflectionAlbedo * (irradiance / (M_PI*gWCViewPreExposure));
#endif
        }
    }
    gWCContinuation[wcVertexCoord(path,i)]=value*gWCViewPreExposure;
}
// Explicit-random Falcor light bridge; shared PT/DDGI light semantics remain unchanged.
bool wcSampleAnalytic(float3 position, LightData light, float2 random, out AnalyticLightSample result)
{
    if(light.type==uint(LightType::Point)) return samplePointLight(position,light,result);
    if(light.type==uint(LightType::Directional)) return sampleDirectionalLight(position,light,result);
    if(light.type==uint(LightType::Distant)) return sampleDistantLight(position,light,random,result);
    if(light.type==uint(LightType::Rect)) return sampleRectAreaLight(position,light,random,result);
    if(light.type==uint(LightType::Disc)) return sampleDiscAreaLight(position,light,random,result);
    if(light.type==uint(LightType::Sphere)) return sampleSphereAreaLight(position,light,random,result);
    return false;
}
float3 wcDirectIrradiance(float3 position, float3 normal, uint2 coord)
{
    float3 irradiance=float3(0.f);
#if USE_ANALYTIC_LIGHTS
    uint count=gScene.getLightCount();
    float sumWeight=0.f,selectedWeight=0.f;
    AnalyticLightSample selected;
    float3 selectedIrradiance=float3(0.f);
    uint selectedIndex=WC_INVALID;
    float3 lightRandom=wcRandom32(coord,0u,1u);
    float reservoirRandom=lightRandom.x;
    uint gridCell=wcLightCell(position);
    uint localCount=gridCell==WC_INVALID?0u:min(gWCLightGridCount[gridCell],128u);
    float stride=float(localCount)/float(max(min(localCount,16u),1u));
    float nextLocal=(floor(min(lightRandom.y*localCount,max(float(localCount)-1.f,0.f)))+.5f)/float(max(min(localCount,16u),1u));
    // Local candidates use the world-cell list; directional lights are all visited.
    for(uint candidateNumber=0u;candidateNumber<localCount+count;++candidateNumber)
    {
        uint l;
        float invProbability=1.f;
        if(candidateNumber<localCount)
        {
            if(candidateNumber!=uint(nextLocal) || nextLocal>=float(localCount)) continue;
            l=gWCLightGridIndices[gridCell*128u+candidateNumber];
            nextLocal+=stride; invProbability=stride;
        }
        else
        {
            l=candidateNumber-localCount;
            let test=gScene.getLight(l);
            if(test.type!=uint(LightType::Directional) && test.type!=uint(LightType::Distant)) continue;
        }
        let light=gScene.getLight(l);
        if(light.type==uint(LightType::Point) && light.cosOpeningAngle<=-1.f)
        {
            float3 delta=light.posW-position;
            if(wcPointEnergyEstimate(dot(delta,delta),light.intensity)<(.001f/.18f)/gWCViewPreExposure) continue;
        }
        AnalyticLightSample candidate;
        if(!wcSampleAnalytic(position,light,wcRandom16(coord,0u,2u).xy,candidate)) continue;
        float3 contribution=candidate.Li*max(0.f,dot(normal,candidate.dir))*gWCViewPreExposure;
        float luminance=dot(contribution,float3(.2126f,.7152f,.0722f));
        float fade=saturate(1.f-pow(.0174532925f/max(luminance,1e-20f),4.f));
        contribution*=fade*fade;
        float weight=log2(1.f+dot(contribution,float3(.2126f,.7152f,.0722f)));
        if(weight<=.0001f) continue;
        float reservoirWeight=weight*invProbability;
        float tau=sumWeight/(sumWeight+reservoirWeight);
        sumWeight+=reservoirWeight;
        if(reservoirRandom<tau) reservoirRandom/=tau;
        else
        {
            selected=candidate;
            selectedWeight=f16tof32(f32tof16(min(weight,65504.f)));
            selectedIrradiance=f16tof32(f32tof16(min(contribution,float3(65504.f))));
            selectedIndex=l;
            reservoirRandom=(reservoirRandom-tau)/(1.f-tau);
        }
        reservoirRandom=clamp(reservoirRandom,0.f,.99999994f);
    }
    if(selectedIndex!=WC_INVALID)
    {
        float3 origin=position+normal*(1.f-saturate(dot(normal,selected.dir)))*.0005f;
        SceneRayQuery<1> shadow;
        if(shadow.traceVisibilityRay(Ray(origin,selected.dir,.001f,max(selected.distance-.0001f,.001f))))
            irradiance=selectedIrradiance*(sumWeight/selectedWeight);
    }
#endif
    return irradiance;
}
[numthreads(8,8,1)]
void directWorldCache(uint3 dispatch : SV_DispatchThreadID)
{
    uint2 coord=dispatch.xy;
    if(coord.x>=gWCPathDim.x || coord.y>=gWCPathDim.y*gWCMaxVertices) return;
    if (gWCSortKey[coord]==65535u) return;
#if CACHE_INDIRECT_ONLY
    // Vertex zero has no predecessor, but cached reflection shading needs its direct term too.
    if (coord.y < gWCPathDim.y && !gWCSpecular) return;
#else
    if (gWCEntry[coord]==WC_INVALID) return;
#endif
    uint4 packed=gWCHitRay[coord];
    float3 direction=wcUnpackDirection(packed.w);
    float3 position=wcRayOrigin(packed)+direction*gWCHitT[coord];
    float3 normal=wcUnpackDirection(gWCNormal[coord]);
    float3 irradiance=wcDirectIrradiance(position,normal,coord);
    gWCDirect[coord]=gWCEmissive[coord]+gWCAlbedo[coord]*(irradiance/M_PI);
}
#endif
