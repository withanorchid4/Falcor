#include "RTXGIDDGI.h"
#include <unordered_set>

namespace
{
// Logical texture payload, NOT Texture::getTextureSizeInBytes(): the latter
// queries driver allocation information and includes implementation alignment.
uint64_t texturePayloadBytes(const Texture& texture)
{
    const auto format = texture.getFormat();
    const uint64_t blockWidth = getFormatWidthCompressionRatio(format);
    const uint64_t blockHeight = getFormatHeightCompressionRatio(format);
    uint64_t bytes = 0;
    for (uint32_t mip = 0; mip < texture.getMipCount(); ++mip)
    {
        const uint64_t blocksX = (uint64_t(texture.getWidth(mip)) + blockWidth - 1) / blockWidth;
        const uint64_t blocksY = (uint64_t(texture.getHeight(mip)) + blockHeight - 1) / blockHeight;
        bytes += blocksX * blocksY * texture.getDepth(mip) * getFormatBytesPerBlock(format);
    }
    const uint64_t faces = texture.getType() == Resource::Type::TextureCube ? 6u : 1u;
    return bytes * texture.getArraySize() * faces * texture.getSampleCount();
}

struct ResourceAccounting
{
    Properties resources;
    std::unordered_set<const void*> seen;
    uint64_t persistent = 0, scratch = 0, diagnostic = 0, buffers = 0, textures = 0;
    uint32_t count = 0;

    bool add(const char* name, const Resource* resource, uint64_t bytes, const char* category, const char* kind, const char* role)
    {
        if (!resource || !seen.insert(resource->getGfxResource()).second) return false;
        Properties entry;
        entry["name"] = std::string(name);
        entry["bytes"] = bytes;
        entry["category"] = std::string(category);
        entry["kind"] = std::string(kind);
        entry["role"] = std::string(role);
        resources[name] = entry;
        if (std::string(category) == "persistent") persistent += bytes;
        else if (std::string(category) == "scratch") scratch += bytes;
        else diagnostic += bytes;
        ++count;
        return true;
    }

    void buffer(const char* name, const ref<Buffer>& resource, const char* category, const char* role)
    {
        if (!resource) return;
        if (add(name, resource.get(), resource->getSize(), category, "Buffer", role)) buffers += resource->getSize();
        // None of the current backends request append/consume counters, but count
        // an actually allocated counter as well if that changes in the future.
        if (resource->getUAVCounter())
        {
            const std::string counterName = std::string(name) + ".uavCounter";
            buffer(counterName.c_str(), resource->getUAVCounter(), category, "UAV counter");
        }
    }

    void texture(const char* name, const ref<Texture>& resource, const char* category, const char* role)
    {
        if (!resource) return;
        const uint64_t bytes = texturePayloadBytes(*resource);
        if (add(name, resource.get(), bytes, category, "Texture", role)) textures += bytes;
    }
};
}

Properties RTXGIDDGI::getCacheResourceStats() const
{
    // Match execute()/bindRayProgram() priority, not merely stale non-null members.
    const bool kajiya = !fixedDepthGather() && !mOptions.amdGI12 && mOptions.kajiya;
    const bool sharc = !fixedDepthGather() && !mOptions.amdGI12 && !kajiya && mOptions.sharc;
    const bool worldCache = !fixedDepthGather() && !mOptions.amdGI12 && !kajiya && !sharc && mOptions.worldCache;
    const bool supported = worldCache || sharc || kajiya;
    ResourceAccounting a;
    if (worldCache)
    {
        a.buffer("mpWCKeys", mpWCKeys, "persistent", "cache hash keys");
        a.buffer("mpWCState", mpWCState, "persistent", "cache age and history");
        a.buffer("mpWCLighting", mpWCLighting, "persistent", "resolved radiance history");
        a.buffer("mpWCAccumulation", mpWCAccumulation, "scratch", "per-update fixed-point accumulation; reset by resolve");
        if (mpWCAdaptiveHistory) a.buffer("mpWCAdaptiveHistory", mpWCAdaptiveHistory, "persistent", "adaptive LOD moments and split decisions");
        if (mpWCAdaptiveMoments) a.buffer("mpWCAdaptiveMoments", mpWCAdaptiveMoments, "scratch", "direct-light moments per frame");
        if (mpWCChildEntry) a.texture("mpWCChildEntry", mpWCChildEntry, "scratch", "refined cache path vertices");
        if (mpWCIndirectLighting) a.buffer("mpWCIndirectLighting", mpWCIndirectLighting, "persistent", "indirect term for near or mixed FG hits");
        if (mpWCIndirectSum) a.buffer("mpWCIndirectSum", mpWCIndirectSum, "scratch", "per-update indirect sum for near FG hits");
        a.buffer("mpWCLightGridCount", mpWCLightGridCount, "scratch", "rebuilt per-update light-grid counts");
        a.buffer("mpWCLightGridIndices", mpWCLightGridIndices, "scratch", "rebuilt per-update light-grid indices");
        a.buffer("mpWCStats", mpWCStats, "diagnostic", "allocated shader statistics; native non-debug path does not write lookup counters");
        a.texture("mpWCBlueNoise", mpWCBlueNoise, "persistent", "algorithm-owned immutable sampling asset");
        a.texture("mpWCSkyCube", mpWCSkyCube, "persistent", "algorithm-owned prefiltered environment");
        a.texture("mpWCSkyMipSource", mpWCSkyMipSource, "scratch", "retained environment sanitization/mip workspace");
        // mpWCSkySource aliases the scene environment: borrowed, not owned.
        a.texture("mpWCHitT", mpWCHitT, "scratch", "update path hit distance");
        a.texture("mpWCSortKey", mpWCSortKey, "scratch", "update path sort key");
        a.texture("mpWCHitRay", mpWCHitRay, "scratch", "update path rays");
        a.texture("mpWCContinuation", mpWCContinuation, "scratch", "update path continuation throughput");
        a.texture("mpWCEntry", mpWCEntry, "scratch", "update path cache entry");
        a.texture("mpWCAlbedo", mpWCAlbedo, "scratch", "update path albedo");
        a.texture("mpWCNormal", mpWCNormal, "scratch", "update path normal");
        a.texture("mpWCEmissive", mpWCEmissive, "scratch", "update path emission");
        a.texture("mpWCDirect", mpWCDirect, "scratch", "update path direct radiance");
        a.texture("mpWCLastRay", mpWCLastRay, "scratch", "terminal path rays");
        a.texture("mpWCLastVertex", mpWCLastVertex, "scratch", "terminal path vertex");
    }
    else if (sharc)
    {
        a.buffer("mpSharcHash", mpSharcHash, "persistent", "allocated hash-key capacity; actual stride includes compact/64-bit variant");
        a.buffer("mpSharcAccum", mpSharcAccum, "scratch", "per-update SDK accumulation");
        a.buffer("mpSharcResolved", mpSharcResolved, "persistent", "resolved radiance history");
        a.buffer("mpSharcStats", mpSharcStats, "diagnostic", "allocated shader statistics");
    }
    else if (kajiya)
    {
        a.buffer("mpKjMeta", mpKjMeta, "persistent", "cache allocation and lifecycle metadata");
        a.buffer("mpKjGrid[0]", mpKjGrid[0], "persistent", "scrolling grid ping-pong capacity");
        a.buffer("mpKjGrid[1]", mpKjGrid[1], "persistent", "scrolling grid ping-pong capacity");
        a.buffer("mpKjCell", mpKjCell, "persistent", "entry-to-cell mapping");
        a.buffer("mpKjLife", mpKjLife, "persistent", "entry lifetime");
        a.buffer("mpKjPool", mpKjPool, "persistent", "free-entry pool");
        a.buffer("mpKjVotes", mpKjVotes, "scratch", "per-update proposal votes");
        a.buffer("mpKjActive", mpKjActive, "scratch", "compacted per-update active-entry list");
        a.buffer("mpKjReady", mpKjReady, "persistent", "entry readiness");
        a.buffer("mpKjSpatial", mpKjSpatial, "persistent", "current entry positions");
        a.buffer("mpKjProposal", mpKjProposal, "persistent", "position proposals consumed next update");
        a.buffer("mpKjSH", mpKjSH, "persistent", "irradiance SH history");
        a.buffer("mpKjAux", mpKjAux, "persistent", "reservoir and radiance history");
        a.buffer("mpKjOccupancy", mpKjOccupancy, "scratch", "active-entry prefix scan workspace");
        a.buffer("mpKjBlockSums", mpKjBlockSums, "scratch", "explicit prefix scan block sums");
        a.buffer("mpKjStats", mpKjStats, "diagnostic", "allocated even when diagnostic shader writes are disabled");
    }
    if (supported)
    {
        // Shared host counters are itemized separately, not hidden in the cache.
        // Include their allocated payload even when diagnostic writes are disabled.
        a.buffer("mpDiagnostics", mpDiagnostics, "diagnostic", "shared host shader diagnostics attributed once to selected backend");
        a.buffer("mpCommonScaleStats", mpCommonScaleStats, "diagnostic", "shared requested-level histogram; allocated even when diagnostics disabled");
    }
    Properties stats;
    stats["schemaVersion"] = 1u;
    stats["backend"] = std::string(fixedDepthGather() ? "None (fixed-depth comparison)" : worldCache ? "WorldCache" : sharc ? "SHaRC" : kajiya ? "Kajiya" : mOptions.amdGI12 ? "AMDGI12" : "DDGI");
    stats["supported"] = supported;
    stats["measurement"] = std::string("allocated unique resource logical payload capacity, not occupied entries or physical VRAM residency");
    stats["residentCapacity"] = true;
    stats["gpuReadbackRequired"] = false;
    stats["persistentBytes"] = a.persistent;
    stats["scratchBytes"] = a.scratch;
    stats["diagnosticBytes"] = a.diagnostic;
    stats["algorithmBytes"] = a.persistent + a.scratch;
    stats["totalBytes"] = a.persistent + a.scratch + a.diagnostic;
    stats["bufferBytes"] = a.buffers;
    stats["textureBytes"] = a.textures;
    stats["resourceCount"] = a.count;
    stats["resources"] = a.resources;
    stats["exclusions"] = std::string("inactive backend allocations; common final-gather/reconstruction/ReSTIR/screen-cache and render-graph input/output resources; DDGI/WRC resources; borrowed scene/environment/geometry/light resources (including mpWCSkySource); driver heap alignment/padding/metadata and physical residency; shader/program/parameter-block/descriptor/sampler/AS allocations; opaque PrefixSum internals and transient staging/readback allocations");
    stats["classification"] = std::string("persistent retains cache history or reusable algorithm assets; scratch is retained capacity used as update/preparation workspace, not a claim of transient allocation; diagnostic is separately itemized and included in totalBytes");
    return stats;
}
