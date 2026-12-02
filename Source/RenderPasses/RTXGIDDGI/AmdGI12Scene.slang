// Falcor-only scene bridge for the native AMD GI-1.2 updater.
// Native visibility buffers keep their reference float4 packing; no new hit
// buffer format is introduced. See AmdGI12Shared.slangh for MIT provenance.
#ifndef AMD_GI12_SCENE_SLANG
#define AMD_GI12_SCENE_SLANG
#include "AmdGI12Shared.slangh"
import Scene.Raytracing;
import Scene.Intersection;
import Scene.Material.ShadingUtils;
import Utils.Sampling.SampleGenerator;
import Utils.Geometry.GeometryHelpers;

Texture2D<PackedHitInfo> gVBuffer;

// Falcor's global GeometryInstanceID already includes GeometryIndex(). Native
// visibility stores this global index in instance_index and zero in
// geometry_index. Keeping the addition makes the constructor usable directly
// with DXR InstanceID()/GeometryIndex() as well; never add geometry twice.
TriangleHit amdGI12MakeTriangleHit(uint instance_index, uint geometry_index,
    uint primitive_index, float2 barycentrics)
{
    TriangleHit hit;
    hit.instanceID = GeometryInstanceID(instance_index, geometry_index);
    hit.primitiveIndex = primitive_index;
    hit.barycentrics = barycentrics;
    return hit;
}

ShadingData amdGI12LoadSurface(uint instance_index, uint geometry_index,
    uint primitive_index, float2 barycentrics, float3 incidentDirection)
{
    TriangleHit hit = amdGI12MakeTriangleHit(instance_index, geometry_index,
        primitive_index, barycentrics);
    VertexData vertex = gScene.getVertexData(hit);
    return gScene.materials.prepareShadingData(vertex,
        gScene.getMaterialID(hit.instanceID), -incidentDirection);
}

ShadingData amdGI12LoadSurface(PackedHitInfo packed, float3 incidentDirection)
{
    TriangleHit hit = HitInfo(packed).getTriangleHit();
    return amdGI12LoadSurface(hit.instanceID.index, 0u, hit.primitiveIndex,
        hit.barycentrics, incidentDirection);
}

// Decode a real visibility record into the native queue's unchanged fields.
// The caller supplies the actual intersection front-face bit (not a guessed
// shading-normal sign). This function intentionally does not own the native
// HashGridCache_Visibility type; the hash helper does.
void amdGI12UnpackTriangleHit(PackedHitInfo packed, out uint instance_index,
    out uint geometry_index, out uint primitive_index, out float2 barycentrics)
{
    TriangleHit hit = HitInfo(packed).getTriangleHit();
    instance_index = hit.instanceID.index;
    geometry_index = 0u;
    primitive_index = hit.primitiveIndex;
    barycentrics = hit.barycentrics;
}

bool amdGI12AlphaRejected(BuiltInTriangleIntersectionAttributes attributes)
{
    GeometryInstanceID instance = getGeometryInstanceID();
    VertexData vertex = getVertexData(instance, PrimitiveIndex(), attributes);
    return gScene.materials.alphaTest(vertex, gScene.getMaterialID(instance), 0.f);
}

// Clip-space convention is Falcor D3D: x/y [-1,1], z [0,1], texture y down.
// The host must bind matching current/previous projection matrices. This is
// world reconstruction, not ray.origin + normal * distance.
float3 amdGI12ReconstructPosition(float2 uv, float depth, float4x4 inverseViewProjection)
{
    float4 h = mul(inverseViewProjection, float4(2.f * uv.x - 1.f,
        1.f - 2.f * uv.y, depth, 1.f));
    return h.xyz / h.w;
}

float3 amdGI12PrimaryDirection(uint2 pixel)
{
    return gScene.camera.computeRayPinhole(pixel, g_BufferDimensions).dir;
}

float3 amdGI12RayOrigin(ShadingData sd, float3 direction)
{
    return computeRayOrigin(sd.posW, dot(sd.faceN, direction) >= 0.f ? sd.faceN : -sd.faceN);
}

// Direction conventions: incidentDirection is A->B; material wo is B->A.
// Values retrieved from the world cache already include this outgoing BRDF.
// Consumers must NOT multiply them by this albedo again.
BSDFProperties amdGI12MaterialProperties(ShadingData sd, inout SampleGenerator sg)
{
    let material = gScene.materials.getMaterialInstance(sd, ExplicitLodTextureSampler(0.f));
    return material.getProperties(sd);
}

#if defined(AMD_GI12_PREPARE_GBUFFER) && AMD_GI12_PREPARE_GBUFFER
cbuffer AmdGI12PrimaryCB { bool g_AmdGI12AdjustPrimaryNormals; };
RWTexture2D<float> g_AmdGI12DepthOut;
RWTexture2D<float4> g_AmdGI12GeometryNormalOut;
RWTexture2D<float4> g_AmdGI12ShadingNormalOut;
RWTexture2D<float2> g_AmdGI12VelocityOut;

// Camera-motion reprojection for static geometry. Object-motion reprojection
// requires previous-vertex positions and is not silently approximated here.
[numthreads(8, 8, 1)]
void amdGI12PrepareGBuffer(uint2 pixel : SV_DispatchThreadID)
{
    if (any(pixel >= g_BufferDimensions)) return;
    HitInfo hit = HitInfo(gVBuffer[pixel]);
    g_AmdGI12DepthOut[pixel] = 1.f;
    g_AmdGI12GeometryNormalOut[pixel] = float4(0.f);
    g_AmdGI12ShadingNormalOut[pixel] = float4(0.f);
    g_AmdGI12VelocityOut[pixel] = float2(0.f);
    if (!hit.isValid()) return;
    ShadingData sd = amdGI12LoadSurface(gVBuffer[pixel], amdGI12PrimaryDirection(pixel));
    float4 current = mul(g_ViewProjection, float4(sd.posW, 1.f));
    float4 previous = mul(g_PreviousViewProjection, float4(sd.posW, 1.f));
    if (current.w <= 0.f || !all(isfinite(current))) return;
    g_AmdGI12DepthOut[pixel] = current.z / current.w;
    // Match primary material policy, including normal maps and two-sided orientation.
    uint hints=g_AmdGI12AdjustPrimaryNormals ? (uint)MaterialInstanceHints::AdjustShadingNormal : 0u;
    let material=gScene.materials.getMaterialInstance(sd,ExplicitLodTextureSampler(0.f),hints);
    let properties=material.getProperties(sd);
    g_AmdGI12GeometryNormalOut[pixel] = float4(.5f * sd.getOrientedFaceNormal() + .5f, 1.f);
    g_AmdGI12ShadingNormalOut[pixel] = float4(.5f * properties.guideNormal + .5f, 1.f);
    if (previous.w > 0.f && all(isfinite(previous)))
    {
        float2 currentUV = current.xy / current.w * float2(.5f, -.5f) + .5f;
        float2 previousUV = previous.xy / previous.w * float2(.5f, -.5f) + .5f;
        g_AmdGI12VelocityOut[pixel] = currentUV - previousUV;
    }
}
#endif
#endif
