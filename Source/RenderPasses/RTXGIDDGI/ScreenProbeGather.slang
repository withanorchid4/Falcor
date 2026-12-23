// Uniform + adaptive placement, inspired by Lumen's screen-probe hierarchy.
// Placement only reads the GBuffer. All tracing remains at probe locations.
#if SCREEN_PROBE_GATHER
uint2 screenProbePixel(uint2 probe) { return min(probe * 16u + 8u, gFrameDim - 1u); }
uint2 screenProbeGrid(uint factor) { return (gFrameDim + factor - 1u) / factor; }
uint screenProbeUniformCount() { return screenProbeGrid(16).x * screenProbeGrid(16).y; }
static const uint kInvalidScreenProbe = 0xffffffffu;

float screenProbeWeight(uint2 pixel, float3 position, float3 normal, uint index, uint factor)
{
    if (index == kInvalidScreenProbe) return 0.f;
    ScreenProbeData b = gScreenProbeData[index];
    if (b.pixel.x == kInvalidScreenProbe) return 0.f;
    float2 axisWeight = saturate(1.f - abs(float2(pixel) - float2(b.pixel)) / float(factor));
    if (any(axisWeight <= 0.f)) return 0.f;
    float depth = length(position - gScene.camera.getPosition());
    float tolerance = max(.01f, depth * .02f);
    float3 delta = b.position - position;
    float normalAgreement = dot(normal, b.normal);
    float plane = max(abs(dot(delta, normal)), abs(dot(delta, b.normal)));
    float depthDifference = abs(length(b.position - gScene.camera.getPosition()) - depth);
    if (normalAgreement < .8f || plane > tolerance || depthDifference > max(tolerance, length(delta)*.9f)) return 0.f;
    return axisWeight.x * axisWeight.y * pow(saturate(normalAgreement), 8.f) * exp(-plane/tolerance);
}

uint screenProbeIndex(int2 cell, uint factor)
{
    uint2 grid = screenProbeGrid(factor);
    if (any(cell < 0) || any(cell >= int2(grid))) return kInvalidScreenProbe;
    uint index = uint(cell.y) * grid.x + uint(cell.x);
    if (factor == 16u) return index;
    if (factor == 8u) return gScreenProbeMap8[index];
    return gScreenProbeMap4[index];
}

float screenProbeCoverage(uint2 pixel, float3 position, float3 normal, uint factor)
{
    float weights = 0.f;
    int2 cell = int2(pixel / factor);
    // Adaptive representatives may move anywhere inside their cell. Include the
    // surrounding 3x3 cells and use their actual positions, not grid centers.
    for (int y = -1; y <= 1; ++y)
        for (int x = -1; x <= 1; ++x)
            weights += screenProbeWeight(pixel, position, normal, screenProbeIndex(cell + int2(x,y), factor), factor);
    return weights;
}

ScreenProbeData screenProbeSurface(uint2 pixel)
{
    ScreenProbeData result = (ScreenProbeData)0;
    result.pixel = uint2(kInvalidScreenProbe);
    HitInfo hit = HitInfo(gVBuffer[pixel]);
    if (!hit.isValid()) return result;
    ShadingData sd = loadTriangleSurface(hit, primaryRayDirection(pixel));
    if (!validSurface(sd)) return result;
    result.pixel = pixel;
    result.position = sd.posW;
    result.normal = sd.getOrientedFaceNormal();
    return result;
}

[shader("raygeneration")]
void screenProbePlace()
{
    uint2 cell = DispatchRaysIndex().xy;
    uint index = cell.y * screenProbeGrid(16).x + cell.x;
    ScreenProbeData probe = screenProbeSurface(screenProbePixel(cell));
    gScreenProbeData[index] = probe;
    if (probe.pixel.x != kInvalidScreenProbe) InterlockedAdd(gScreenProbeCounters[3], 1u);
}

void screenProbePlaceAdaptive(uint factor)
{
    uint2 cell = DispatchRaysIndex().xy;
    uint mapIndex = cell.y * screenProbeGrid(factor).x + cell.x;
    uint result = kInvalidScreenProbe;
    ScreenProbeData selected = (ScreenProbeData)0;
    float bestDistance = FLT_MAX;
    uint2 begin = cell * factor, end = min(begin + factor, gFrameDim);
    float2 center = (float2(begin) + float2(end) - 1.f) * .5f;
    // Scan every pixel, not only subcell centers: thin surfaces can miss every
    // regular center at both refinement levels. Pick a real uncovered surface.
    for (uint y = begin.y; y < end.y; ++y)
        for (uint x = begin.x; x < end.x; ++x)
        {
            uint2 pixel = uint2(x,y);
            float distance = dot(float2(pixel)-center, float2(pixel)-center);
            if (distance >= bestDistance) continue;
            ScreenProbeData candidate = screenProbeSurface(pixel);
            if (candidate.pixel.x == kInvalidScreenProbe) continue;
            float coverage = screenProbeCoverage(pixel, candidate.position, candidate.normal, 16u);
            if (factor == 4u) coverage += screenProbeCoverage(pixel, candidate.position, candidate.normal, 8u);
            if (coverage > 1e-6f) continue;
            selected = candidate;
            bestDistance = distance;
        }
    if (bestDistance < FLT_MAX)
    {
        uint slot;
        InterlockedAdd(gScreenProbeCounters[0], 1u, slot);
        if (slot < gScreenProbeAdaptiveCapacity)
        {
            result = screenProbeUniformCount() + slot;
            gScreenProbeData[result] = selected;
            InterlockedAdd(gScreenProbeCounters[factor == 8u ? 4u : 5u], 1u);
        }
        else InterlockedAdd(gScreenProbeCounters[1], 1u);
    }
    // Each level writes only its own map and reads completed coarser levels.
    if (factor == 8u) gScreenProbeMap8[mapIndex] = result;
    else gScreenProbeMap4[mapIndex] = result;
}

[shader("raygeneration")]
void screenProbePlaceAdaptive8() { screenProbePlaceAdaptive(8u); }
[shader("raygeneration")]
void screenProbePlaceAdaptive4() { screenProbePlaceAdaptive(4u); }

[shader("raygeneration")]
void screenProbeTrace()
{
    uint index = DispatchRaysIndex().x;
    uint count = screenProbeUniformCount() + min(gScreenProbeCounters[0], gScreenProbeAdaptiveCapacity);
    if (index >= count) return;
    uint2 pixel = gScreenProbeData[index].pixel;
    gScreenProbeIrradiance[index] = float4(0.f);
    if (pixel.x == kInvalidScreenProbe) return;
    HitInfo hit = HitInfo(gVBuffer[pixel]);
    if (!hit.isValid()) return;
    ShadingData a = loadTriangleSurface(hit, primaryRayDirection(pixel));
    if (!validSurface(a)) return;
    float3 n = a.getOrientedFaceNormal();
    float3 tangent = normalize(cross(abs(n.z) < .999f ? float3(0,0,1) : float3(0,1,0), n));
    float3 bitangent = cross(n, tangent);
    DDGIVolumeDescGPU volume = (DDGIVolumeDescGPU)0;
#if !LUMEN_WORLD_CACHE && !SHARC_CACHE && !KAJIYA_CACHE && !AMD_GI12_CACHE
    volume = UnpackDDGIVolumeDescGPU(DDGIVolumes[0]);
#endif
    // Irrational frame/probe phase gives deterministic rotation without RNG state.
    float rotation = frac(float(gFrameCount) * .61803398875f + float(index) * .754877666f);
    // Shift both dimensions: azimuth-only rotation would retain fixed radial rings.
    float radialShift = frac(float(gFrameCount) * .41421356237f + float(index) * .569840291f);
    float3 sum = float3(0.f);
    SampleGenerator sg = SampleGenerator(pixel, gFrameCount);
    for (uint i = 0; i < 64u; ++i)
    {
        float u = frac((float(i) + .5f) / 64.f + radialShift);
        float phi = 2.f * M_PI * frac(float(reversebits(i)) * 2.3283064365386963e-10f + rotation);
        float3 direction = tangent * (sqrt(u) * cos(phi)) + bitangent * (sqrt(u) * sin(phi)) + n * sqrt(1.f-u);
        RayDesc ray;
        ray.Origin = computeRayOrigin(a.posW, n);
        ray.Direction = direction; ray.TMin = 0.f; ray.TMax = FLT_MAX;
        ProbeRayPayload payload = {}; payload.hitT = -1.f;
        TraceRay(gScene.rtAccel, RAY_FLAG_NONE, 0xff, 0, rayTypeCount, 0, ray, payload);
        float3 radiance = float3(0.f);
        if (payload.hitT < 0.f) radiance = evaluateProbeMiss(direction);
        else
        {
            ShadingData b = loadTriangleSurface(HitInfo(payload.hit), direction);
            if (validSurface(b)) radiance = finalGatherHitRadiance(a.posW, b, direction, payload.hitT,
                float3(1.f), (uint)LobeType::DiffuseReflection, volume, sg);
        }
        sum += finiteRadiance(radiance, 3u);
    }
    // Cosine PDF cancels Lambertian cos/pi; store incident irradiance / pi.
    gScreenProbeIrradiance[index] = float4(sum / 64.f, 1.f);
}

[shader("raygeneration")]
void screenProbeResolve()
{
    uint2 pixel = DispatchRaysIndex().xy;
    HitInfo hit = HitInfo(gVBuffer[pixel]);
    if (!hit.isValid()) return;
    ShadingData a = loadTriangleSurface(hit, primaryRayDirection(pixel));
    if (!validSurface(a)) return;
    float3 sum = float3(0.f); float weights = 0.f;
    for (uint factor = 16u; factor >= 4u; factor /= 2u)
    {
        int2 cell = int2(pixel / factor);
        for (int y = -1; y <= 1; ++y)
            for (int x = -1; x <= 1; ++x)
            {
                uint index = screenProbeIndex(cell + int2(x,y), factor);
                float w = screenProbeWeight(pixel, a.posW, a.getOrientedFaceNormal(), index, factor);
                if (w <= 0.f) continue;
                float4 value = gScreenProbeIrradiance[index];
                if (value.w == 0.f) continue;
                sum += value.rgb * w; weights += w;
            }
    }
    // Budget exhaustion or multiple incompatible surfaces inside a 4x4 cell
    // can still leave holes. Count them; never trace a per-pixel fallback ray.
    float3 indirect = float3(0.f);
    if (weights > 1e-6f)
    {
        let material = gScene.materials.getMaterialInstance(a, ExplicitLodTextureSampler(0.f), primaryMaterialHints());
        indirect = finiteRadiance(material.getProperties(a).diffuseReflectionAlbedo * (sum / weights) * gIntensity, 3u);
    }
    else InterlockedAdd(gScreenProbeCounters[2], 1u);
    gOutputColor[pixel] = float4(finiteRadiance(gOutputColor[pixel].rgb + indirect, 3u), 1.f);
#if OUTPUT_INDIRECT
    gOutputIndirect[pixel] += float4(indirect, 0.f);
#endif
#if OUTPUT_GATHER_DIFFUSE
    gOutputGatherDiffuse[pixel] = float4(indirect, 1.f);
#endif
}
#endif
