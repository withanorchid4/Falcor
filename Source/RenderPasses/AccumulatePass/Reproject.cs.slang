// Bounded reprojection in motion; FP32 progressive accumulation while stationary.
import Utils.Math.MathHelpers;

cbuffer PerFrameCB
{
    uint2 gResolution;
    uint gHistoryLimit;
    bool gHistoryValid;
    bool gStationary;
    bool gStaticHistoryValid;
    float4x4 gInverseProjection;
    float4x4 gPreviousFromCurrentView;
};
Texture2D<float4> gCurrent, gNormal, gHistoryColor;
Texture2D<float2> gDepth, gMotion;
Texture2D<uint2> gHistoryGeometry;
RWTexture2D<float4> gNextColor, gOutput;
RWTexture2D<uint2> gNextGeometry;
RWTexture2D<float4> gStaticSum; // RGB sum + per-pixel sample count; never FP16.
#if OUTPUT_HISTORY_LENGTH
RWTexture2D<float> gHistoryLength;
#endif

uint packNormal(float3 n)
{
    uint2 oct = uint2(round(saturate(ndir_to_oct_unorm(n)) * 65535.f));
    return oct.x | (oct.y << 16);
}
float3 unpackNormal(uint packed)
{
    return oct_to_ndir_unorm(float2(packed & 65535u, packed >> 16) / 65535.f);
}

[numthreads(8,8,1)]
void main(uint3 tid : SV_DispatchThreadID)
{
    uint2 pixel = tid.xy;
    if (any(pixel >= gResolution)) return;
    float4 current = gCurrent[pixel];
    float3 normal = gNormal[pixel].xyz;
    float2 depth = gDepth[pixel];
    bool surface = all(isfinite(normal)) && dot(normal,normal) > .5f && isfinite(depth.x) && depth.x > 0.f;
    if (surface) normal = normalize(normal);
    float2 motion = gMotion[pixel];
    float2 uv = (float2(pixel) + .5f) / float2(gResolution);
    float2 previousUV = uv + motion;
    float3 history = 0.f;
    float count = 0.f, weights = 0.f;
    if (!(gStationary && gStaticHistoryValid) && gHistoryValid && surface && all(isfinite(current)) && all(isfinite(motion)) &&
        all(previousUV >= 0.f) && all(previousUV < 1.f) && length(motion) < .25f)
    {
        // GBuffer linearZ is clip.w, i.e. -view.z for the perspective camera.
        // Predict depth in the PREVIOUS view, so camera dolly/rotation does not
        // accidentally compare depths measured in two different camera spaces.
        float4 viewRay = mul(gInverseProjection, float4(uv * float2(2,-2) + float2(-1,1), 1, 1));
        float3 viewPosition = viewRay.xyz * (depth.x / -viewRay.z);
        float expectedDepth = -mul(gPreviousFromCurrentView, float4(viewPosition,1)).z;
        float slope = isfinite(depth.y) ? abs(depth.y) : 0.f;
        float tolerance = max(.002f, .01f * expectedDepth) + 2.f * slope * expectedDepth / max(depth.x,.001f);
        float2 historyPixel = previousUV * float2(gResolution) - .5f;
        int2 base = int2(floor(historyPixel));
        float2 f = frac(historyPixel);
        for (uint i = 0; i < 4; ++i)
        {
            int2 offset = int2(i & 1u, i >> 1u);
            int2 tap = base + offset;
            if (any(tap < 0) || any(tap >= int2(gResolution))) continue;
            uint2 geometry = gHistoryGeometry[tap];
            float previousDepth = asfloat(geometry.x);
            if (!(expectedDepth > 0.f) || !(previousDepth > 0.f) || !isfinite(previousDepth) ||
                abs(previousDepth - expectedDepth) > tolerance || dot(normal,unpackNormal(geometry.y)) < .9f) continue;
            float4 value = gHistoryColor[tap];
            if (value.w < 1.f || !all(isfinite(value))) continue;
            float2 axis = lerp(1.f-f, f, float2(offset));
            float w = axis.x * axis.y;
            history += value.rgb * w;
            count += value.w * w;
            weights += w;
        }
    }
    float3 result = current.rgb;
    float historyLength = 1.f;
    if (gStationary)
    {
        float4 sum = float4(0.f);
        if (gStaticHistoryValid) sum = gStaticSum[pixel];
        else if (weights > .01f)
        {
            // Seed from the last moving estimate to avoid a noise pop on stop.
            // Its finite contribution washes out as new static samples arrive.
            float seedCount = min(count/weights, float(gHistoryLimit));
            sum = float4(history/weights * seedCount, seedCount);
        }
        sum += float4(current.rgb, 1.f);
        gStaticSum[pixel] = sum;
        historyLength = sum.w;
        result = sum.rgb / sum.w;
        // No neighborhood clamp, bilinear resampling, history cap or FP16
        // feedback here: all of these prevent long static convergence.
    }
    else if (weights > .01f)
    {
        history /= weights;
        count /= weights;
        // Loose clamp: tight min/max of sparse screen-probe lighting would erase
        // temporal denoising on a flat, uniformly noisy 16x16 probe footprint.
        float3 lo = current.rgb, hi = current.rgb;
        for (int y = -1; y <= 1; ++y) for (int x = -1; x <= 1; ++x)
        {
            int2 tap = clamp(int2(pixel) + int2(x,y), int2(0), int2(gResolution)-1);
            float3 color = gCurrent[tap].rgb;
            if (!all(isfinite(color))) continue;
            lo = min(lo,color); hi = max(hi,color);
        }
        float3 padding = .25f * max(abs(current.rgb), float3(.02f));
        history = clamp(history, lo-padding, hi+padding);
        // Keep faster response while moving, and bounded EMA once history fills.
        float limit = length(motion * float2(gResolution)) > .5f ? min(gHistoryLimit,8u) : gHistoryLimit;
        historyLength = min(count + 1.f, limit);
        result = lerp(history, current.rgb, 1.f/historyLength);
    }
    gOutput[pixel] = float4(result,current.a);
    // Compact FP16 lighting/count + FP32 depth/packed normal: 32 bytes/pixel
    // for BOTH moving-history buffers together, plus the 16-byte FP32 static
    // sum reused from progressive accumulation. HDR outside FP16 is not reused
    // during motion; static sums/output remain FP32 without this range limit.
    bool reusable = surface && all(isfinite(result)) && all(abs(result) <= 65504.f);
    gNextColor[pixel] = float4(reusable ? result : float3(0.f), reusable ? min(historyLength,float(gHistoryLimit)) : 0.f);
    gNextGeometry[pixel] = reusable ? uint2(asuint(depth.x),packNormal(normal)) : uint2(0);
#if OUTPUT_HISTORY_LENGTH
    gHistoryLength[pixel] = surface ? min(historyLength,65504.f) : 0.f;
#endif
}
