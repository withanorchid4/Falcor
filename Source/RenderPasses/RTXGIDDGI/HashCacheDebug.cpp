#include "RTXGIDDGI.h"
#include "imgui.h"
#include <cmath>

namespace
{
// Clip before dividing by w. A hovered cell may contain the camera or cross
// the near plane, so the dash loop must be bounded by the viewport.
void drawCellEdge(ImDrawList* draw, float4 a, float4 b, const ImVec2& size)
{
    auto clip = [&](float da, float db)
    {
        if (da < 0.f && db < 0.f) return false;
        if (da < 0.f) a += (b - a) * (da / (da - db));
        else if (db < 0.f) b += (a - b) * (db / (db - da));
        return true;
    };
    if (!clip(a.z, b.z) || !clip(a.w - a.z, b.w - b.z) ||
        !clip(a.w + a.x, b.w + b.x) || !clip(a.w - a.x, b.w - b.x) ||
        !clip(a.w + a.y, b.w + b.y) || !clip(a.w - a.y, b.w - b.y) ||
        !(a.w > 0.f && b.w > 0.f)) return;

    auto screen = [&](float4 p) { return float2(1.f + p.x / p.w, 1.f - p.y / p.w) * float2(size.x, size.y) * .5f; };
    float2 start = screen(a), delta = screen(b) - start;
    float len = length(delta);
    if (!std::isfinite(len) || len < .5f) return;
    delta /= len;
    for (float t = 0.f; t < len; t += 11.f)
    {
        float2 p = start + t * delta, q = start + std::min(t + 7.f, len) * delta;
        draw->AddLine({p.x, p.y}, {q.x, q.y}, IM_COL32(0, 0, 0, 220), 3.5f);
        draw->AddLine({p.x, p.y}, {q.x, q.y}, IM_COL32(65, 245, 255, 255), 1.6f);
    }
}
}

bool RTXGIDDGI::onMouseEvent(const MouseEvent& event)
{
    if (event.type == MouseEvent::Type::Move) mHashCursor = event.pos;
    return false;
}

void RTXGIDDGI::updateHashCacheDebug(RenderContext* context, const RenderData& data)
{
    auto& d = mHashDebug;
    if (!mOptions.worldCache || mOptions.kajiya || mOptions.amdGI12 || fixedDepthGather() ||
        (mOptions.sharc ? (!mpSharcHash || !mpSharcResolved) : (!mpWCKeys || !mpWCLighting)))
    {
        d = {};
        return;
    }
    if (!d.pass)
    {
        ProgramDesc desc;
        desc.addShaderModules(mpScene->getShaderModules());
        desc.addShaderLibrary("RenderPasses/RTXGIDDGI/WorldCacheDenseEvaluate.cs.slang").csEntry("hashCacheDebug");
        desc.addTypeConformances(mpScene->getTypeConformances());
        auto defines = mpScene->getSceneDefines();
        defines.add("WC_ADAPTIVE", useAdaptiveLOD(mOptions) ? "1" : "0");
        defines.add("DENSE_CACHE", mOptions.sharc ? "1" : "0");
        defines.add("DENSE_SHARC_COMPACT", mOptions.sharcCompact ? "1" : "0");
        defines.add("USE_ANALYTIC_LIGHTS", "0");
        d.pass = ComputePass::create(mpDevice, desc, defines, true);
        d.output = mpDevice->createStructuredBuffer(sizeof(float4), uint32_t(std::size(d.rows)));
        d.readback = mpDevice->createBuffer(sizeof(d.rows), ResourceBindFlags::None, MemoryType::ReadBack);
        d.fence = mpDevice->createFence();
    }
    // Keep at most one pick in flight. Don't stall the render thread on readback.
    if (d.pending)
    {
        if (d.fence->getCurrentValue() < d.pending) return;
        d.readback->getBlob(d.rows, 0, sizeof(d.rows));
        d.pixel = d.pendingPixel;
        d.ready = true;
    }
    auto vbuffer = data.getTexture("vbuffer");
    uint2 dim(vbuffer->getWidth(), vbuffer->getHeight());
    d.pendingPixel = min(uint2(clamp(mHashCursor, float2(0.f), float2(1.f)) * float2(dim)), dim - uint2(1));
    auto root = d.pass->getRootVar();
    bindSurfaceCacheRead(context, root, vbuffer);
    root["HashDebugCB"]["gDebugPixel"] = d.pendingPixel;
    root["gDebugRows"] = d.output;
    d.pass->execute(context, uint3(1));
    context->copyBufferRegion(d.readback.get(), 0, d.output.get(), 0, sizeof(d.rows));
    context->submit(false);
    d.pending = context->signal(d.fence.get());
}

void RTXGIDDGI::renderHashCacheDebugUI(Gui::Widgets& widgets)
{
    if (widgets.checkbox("Hash Cache Debug View", mOptions.hashCacheDebugView)) mHashDebug = {};
    if (!mOptions.hashCacheDebugView) return;
    if (fixedDepthGather()) { widgets.text("Cache inactive in fixed-depth mode."); return; }
    const auto& d = mHashDebug;
    if (!d.ready) { widgets.text("Picking surface..."); return; }
    const auto& r = d.rows;
    if (r[3].w == 0.f) { widgets.text("No surface under cursor."); return; }
    ImGui::Text("Pixel %u, %u    LOD %d    %.5g m", d.pixel.x, d.pixel.y, int(r[1].w), r[0].w);
    ImGui::Text("Cell (%d, %d, %d)", int(r[0].x), int(r[0].y), int(r[0].z));
    ImGui::Text("Normal (%+.3f, %+.3f, %+.3f)", r[1].x, r[1].y, r[1].z);
    if (mOptions.sharc)
    {
        widgets.checkbox("Raw SHaRC (demodulated)", mShowRawSharc);
        if (!mShowRawSharc) widgets.text("All bins use the hovered material.");
    }
    if (mOptions.cacheIndirectOnly) widgets.text("Indirect only (excludes direct light and emission)");
    widgets.text(mOptions.sharc && mShowRawSharc ? "XYZ normal signs | Raw RGB | Slot" : "Normal bin | Radiance RGB | Slot");
    widgets.tooltip("Surface normal bins, not outgoing ray directions. * marks the hovered normal. Exact level only. A miss differs from valid black.");
    const char* axes[] = {"+X", "-X", "+Y", "-Y", "+Z", "-Z"};
    const char* signs[] = {"+++", "-++", "+-+", "--+", "++-", "-+-", "+--", "---"};
    for (int i = 0; i < (mOptions.sharc ? 8 : 6); ++i)
    {
        const bool selected = i == int(r[2].w);
        const char* bin = mOptions.sharc ? signs[i] : axes[i];
        const float4 row = r[4 + i];
        float3 rgb = row.xyz();
        if (mOptions.sharc && !mShowRawSharc) rgb *= r[2].xyz();
        if (selected) ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(.35f, 1.f, 1.f, 1.f));
        if (row.w < 0.f) ImGui::Text("%c %-3s   miss", selected ? '*' : ' ', bin);
        else ImGui::Text("%c %-3s   %.4g  %.4g  %.4g   #%d", selected ? '*' : ' ', bin, rgb.x, rgb.y, rgb.z, int(row.w));
        if (selected) ImGui::PopStyleColor();
    }
}

void RTXGIDDGI::renderOverlayUI(RenderContext*)
{
    if (!mpScene || !mOptions.hashCacheDebugView || !mHashDebug.ready || mHashDebug.rows[3].w == 0.f) return;
    const auto vp = mpScene->getCamera()->getViewProjMatrix();
    const float4 cell = mHashDebug.rows[0];
    auto draw = ImGui::GetBackgroundDrawList();
    float4 corners[8];
    for (int i = 0; i < 8; ++i)
    {
        float3 offset(float(i & 1), float((i >> 1) & 1), float(i >> 2));
        // Both backends add 1e-4 world units to the hit before quantization.
        float3 p = (float3(cell.xyz()) + offset) * cell.w - float3(1e-4f);
        corners[i] = math::mul(vp, float4(p, 1.f));
        for (int bit : {1, 2, 4})
            if (i & bit) drawCellEdge(draw, corners[i ^ bit], corners[i], ImGui::GetIO().DisplaySize);
    }
}
