#include "NativeBrixelizer.h"
#include "Core/API/NativeHandleTraits.h"
#include "Scene/Animation/AnimationController.h"
#include <FidelityFX/host/ffx_brixelizer.h>
#include <FidelityFX/host/backends/dx12/ffx_dx12.h>
#include <algorithm>
#include <cmath>
#include <unordered_set>
using namespace Falcor;
namespace {
void check(FfxErrorCode e) { FALCOR_CHECK(e == FFX_OK, "Native Brixelizer SDK error {}", uint32_t(e)); }
FfxResource wrap(const ref<Resource>& r, FfxResourceStates state, uint32_t stride = 0)
{
    auto p = r->getNativeHandle().as<ID3D12Resource*>();
    auto d = ffxGetResourceDescriptionDX12(p); if (stride) d.stride = stride;
    return ffxGetResourceDX12(p, d, L"Falcor native Brixelizer", state);
}
}
struct NativeBrixelizer::Impl
{
    ref<Device> device;
    Config config;
    std::vector<uint8_t> backend;
    std::unique_ptr<FfxBrixelizerContext> context;
    std::unique_ptr<FfxBrixelizerBakedUpdateDescription> baked;
    ref<Texture> atlas;
    ref<Buffer> bricks, scratch, trees[24], maps[24];
    ref<ComputePass> trace;
    ref<ComputePass> diagnostic[7];
    ref<Texture> oracle, witness;
    ref<Sampler> sampler;
    ref<Scene> scene;
    ref<Buffer> registeredVB, registeredIB;
    std::vector<uint32_t> ids;
    std::vector<float4x4> transforms;
    uint32_t dynamicInstanceCount = 0;
    std::vector<uint8_t> dynamic; // Per geometry instance: its scene-graph node or an ancestor is driven by an animation.
    uint32_t vbIndex = 0, ibIndex = 0, frame = 0;
    uint64_t bytes = 0, scratchBytes = 0;
    FfxBrixelizerStats stats = {};
    ref<Buffer> buffer(uint64_t size) {
        bytes += size;
        return device->createStructuredBuffer(4, uint32_t((size + 3) / 4), ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess);
    }
};
NativeBrixelizer::NativeBrixelizer(ref<Device> device, const Config& config) : m(std::make_unique<Impl>())
{
    FALCOR_CHECK(device->getType() == Device::Type::D3D12, "Native Brixelizer requires DX12");
    FALCOR_CHECK(config.cascades > 0 && config.cascades <= 8 && config.startCascade <= config.endCascade && config.endCascade < config.cascades, "Invalid native cascade range");
    FALCOR_CHECK(std::isfinite(config.brickSize) && config.brickSize > 0 && std::isfinite(config.solveEpsilon) && config.solveEpsilon > 0 && config.maxReferences > 0 && config.triangleSwapBytes > 0 && config.maxBricks > 0, "Invalid native size, epsilon or update budget");
    m->device = device; m->config = config;
    m->backend.resize(ffxGetScratchMemorySizeDX12(FFX_BRIXELIZER_CONTEXT_COUNT));
    FfxBrixelizerContextDescription d = {};
    check(ffxGetInterfaceDX12(&d.backendInterface, ffxGetDeviceDX12(device->getNativeHandle().as<ID3D12Device*>()), m->backend.data(), m->backend.size(), FFX_BRIXELIZER_CONTEXT_COUNT));
    d.flags = FFX_BRIXELIZER_CONTEXT_FLAG_ALL_DEBUG; d.numCascades = config.cascades;
    for (uint32_t i=0;i<d.numCascades;i++) {
        d.cascadeDescs[i].flags = FfxBrixelizerCascadeFlag(FFX_BRIXELIZER_CASCADE_STATIC | FFX_BRIXELIZER_CASCADE_DYNAMIC);
        d.cascadeDescs[i].voxelSize = config.brickSize * std::pow(2.f, float(i));
    }
    m->baked = std::make_unique<FfxBrixelizerBakedUpdateDescription>();
    m->atlas = device->createTexture3D(512,512,512,ResourceFormat::R8Unorm,1,nullptr,ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess);
    m->bytes += 512ull*512*512;
    m->bricks = m->buffer(FFX_BRIXELIZER_BRICK_AABBS_SIZE);
    for (uint32_t i=0;i<24;i++) { m->trees[i] = m->buffer(FFX_BRIXELIZER_CASCADE_AABB_TREE_SIZE); m->maps[i] = m->buffer(FFX_BRIXELIZER_CASCADE_BRICK_MAP_SIZE); }
    Sampler::Desc sd; sd.setFilterMode(TextureFilteringMode::Linear,TextureFilteringMode::Linear,TextureFilteringMode::Point);
    sd.setAddressingMode(TextureAddressingMode::Wrap,TextureAddressingMode::Wrap,TextureAddressingMode::Wrap); m->sampler = device->createSampler(sd);
    auto context = std::make_unique<FfxBrixelizerContext>();
    check(ffxBrixelizerContextCreate(&d, context.get())); m->context = std::move(context);
}
NativeBrixelizer::~NativeBrixelizer()
{
    if (m->context) { m->device->getRenderContext()->submit(true); ffxBrixelizerContextDestroy(m->context.get()); }
}
void NativeBrixelizer::update(RenderContext* c, const ref<Scene>& scene)
{
    auto vao = scene->getMeshVao(); auto vb = vao->getVertexBuffer(0), ib = vao->getIndexBuffer();
    FALCOR_CHECK(vb && ib, "Native integration requires indexed triangle geometry");
    c->resourceBarrier(vb.get(), Resource::State::NonPixelShader); c->resourceBarrier(ib.get(), Resource::State::NonPixelShader);
    if (!m->scene) {
        m->scene = scene; m->registeredVB = vb; m->registeredIB = ib;
        FfxBrixelizerBufferDescription bd[2] = {};
        bd[0].buffer = wrap(vb, FFX_RESOURCE_STATE_COMPUTE_READ); bd[0].outIndex = &m->vbIndex;
        bd[1].buffer = wrap(ib, FFX_RESOURCE_STATE_COMPUTE_READ); bd[1].outIndex = &m->ibIndex;
        check(ffxBrixelizerRegisterBuffers(m->context.get(),bd,2));
        m->ids.resize(scene->getGeometryInstanceCount(), FFX_BRIXELIZER_INVALID_ID);
        m->transforms.resize(m->ids.size());
        // Only animations whose target node is an ancestor of (or equal to) an instance's node move geometry.
        // Camera/light animations target their own nodes and must not force the whole scene to be dynamic.
        std::unordered_set<uint32_t> animatedNodes;
        for (const auto& a : scene->getAnimations()) animatedNodes.insert(a->getNodeID().get());
        m->dynamic.assign(m->ids.size(), 0);
        for (uint32_t i=0;i<m->ids.size();i++) {
            for (NodeID n{ scene->getGeometryInstance(i).globalMatrixID }; n.isValid(); n = scene->getParentNodeID(n))
                if (animatedNodes.count(n.get())) { m->dynamic[i] = 1; break; }
        }
        m->dynamicInstanceCount = (uint32_t)std::count(m->dynamic.begin(), m->dynamic.end(), uint8_t(1));
        logInfo("NativeBrixelizer: {} animations, {} of {} geometry instances dynamic", scene->getAnimations().size(), m->dynamicInstanceCount, m->ids.size());
    }
    FALCOR_CHECK(m->registeredVB == vb && m->registeredIB == ib && m->ids.size() == scene->getGeometryInstanceCount(), "Scene geometry resources changed; rebuild native context before updating");
    auto& matrices = scene->getAnimationController()->getGlobalMatrices();
    for(uint32_t i=0;i<m->ids.size();i++) {
        auto inst = scene->getGeometryInstance(i); if(inst.getType()!=GeometryType::TriangleMesh) continue;
        auto mesh = scene->getMesh(MeshID(inst.geometryID));
        FALCOR_CHECK(mesh.useVertexIndices() && !mesh.isDynamic(), "Native integration supports static indexed meshes with rigid transforms only");
        auto transform = matrices[inst.globalMatrixID];
        const bool dynamicRigid = m->dynamic[i] != 0;
        if(!dynamicRigid && m->ids[i]!=FFX_BRIXELIZER_INVALID_ID && std::memcmp(&transform,&m->transforms[i],sizeof(transform))==0) continue;
        if(!dynamicRigid && m->ids[i]!=FFX_BRIXELIZER_INVALID_ID) check(ffxBrixelizerDeleteInstances(m->context.get(),&m->ids[i],1));
        FfxBrixelizerInstanceDescription d = {}; d.maxCascade = m->config.cascades-1;
        auto bounds = scene->getMeshBounds(inst.geometryID).transform(transform);
        for(uint32_t row=0;row<3;row++) { d.aabb.min[row]=bounds.minPoint[row]; d.aabb.max[row]=bounds.maxPoint[row]; for(uint32_t col=0;col<4;col++) d.transform[row*4+col]=transform[row][col]; }
        d.indexFormat=mesh.use16BitIndices()?FFX_INDEX_TYPE_UINT16:FFX_INDEX_TYPE_UINT32;
        d.indexBuffer=m->ibIndex; d.indexBufferOffset=mesh.ibOffset*4; d.triangleCount=mesh.getTriangleCount();
        d.vertexBuffer=m->vbIndex; d.vertexStride=sizeof(PackedStaticVertexData); d.vertexBufferOffset=mesh.vbOffset*d.vertexStride;
        d.vertexCount=mesh.vertexCount; d.vertexFormat=FFX_SURFACE_FORMAT_R32G32B32_FLOAT; d.outInstanceID=&m->ids[i];
        d.flags=dynamicRigid?FFX_BRIXELIZER_INSTANCE_FLAG_DYNAMIC:FFX_BRIXELIZER_INSTANCE_FLAG_NONE;
        check(ffxBrixelizerCreateInstances(m->context.get(),&d,1)); m->transforms[i]=transform;
    }
    FfxBrixelizerUpdateDescription d = {}; d.frameIndex=m->frame++;
    auto center=scene->getCamera()->getPosition(); for(uint32_t i=0;i<3;i++) d.sdfCenter[i]=center[i];
    auto uav=[&](const ref<Resource>& r, uint32_t stride=0) { c->resourceBarrier(r.get(),Resource::State::UnorderedAccess); return wrap(r,FFX_RESOURCE_STATE_UNORDERED_ACCESS,stride); };
    d.resources.sdfAtlas=uav(m->atlas); d.resources.brickAABBs=uav(m->bricks,4);
    for(uint32_t i=0;i<24;i++) { d.resources.cascadeResources[i].aabbTree=uav(m->trees[i],4); d.resources.cascadeResources[i].brickMap=uav(m->maps[i],4); }
    d.maxReferences=m->config.maxReferences; d.triangleSwapSize=m->config.triangleSwapBytes; d.maxBricksPerBake=m->config.maxBricks;
    size_t needed=0; d.outScratchBufferSize=&needed; d.outStats=&m->stats;
    check(ffxBrixelizerBakeUpdate(m->context.get(),&d,m->baked.get()));
    if(!m->scratch || needed>m->scratchBytes) { c->submit(true); m->scratch=m->buffer(needed); m->scratchBytes=needed; }
    auto scratch=uav(m->scratch,4);
    c->getLowLevelData()->closeEncoders();
    auto list=c->getLowLevelData()->getCommandBufferNativeHandle().as<ID3D12GraphicsCommandList*>();
    auto error=ffxBrixelizerUpdate(m->context.get(),m->baked.get(),scratch,ffxGetCommandListDX12(list));
    c->setPendingCommands(true); c->unbindCustomGPUDescriptorPool(); check(error);
    c->uavBarrier(m->atlas.get()); c->resourceBarrier(m->atlas.get(),Resource::State::NonPixelShader);
    for(uint32_t i=0;i<24;i++) { c->resourceBarrier(m->trees[i].get(),Resource::State::NonPixelShader); c->resourceBarrier(m->maps[i].get(),Resource::State::NonPixelShader); }
    c->resourceBarrier(m->bricks.get(),Resource::State::NonPixelShader);
}
void NativeBrixelizer::trace(RenderContext* c, const ref<Scene>& scene, const ref<Texture>& output)
{
    if(!m->trace) {
        ProgramDesc d; d.addShaderLibrary((std::filesystem::path(__FILE__).parent_path()/"NativeBrixelizer.cs.slang").string()).csEntry("main");
        DefineList defs; defs.add("NATIVE_SDK_TRACE_HEADER", "\"" FALCOR_NATIVE_SDK_TRACE_HEADER "\"");
        m->trace=ComputePass::create(m->device,d,defs,true);
    }
    FfxBrixelizerContextInfo info={}; check(ffxBrixelizerGetContextInfo(m->context.get(),&info));
    auto v=m->trace->getRootVar(); v["gContext"].setBlob(info); v["CameraCB"]["gCameraData"].setBlob(scene->getCamera()->getData());
    v["Params"]["gFrameDim"]=uint2(output->getWidth(),output->getHeight());
    v["Params"]["gStart"]=m->config.startCascade+2*m->config.cascades; v["Params"]["gEnd"]=m->config.endCascade+2*m->config.cascades;
    v["Params"]["gSolveEpsilon"]=m->config.solveEpsilon;
    v["gAtlas"]=m->atlas; v["gBricks"]=m->bricks; v["gSampler"]=m->sampler; v["gResult"]=output;
    for(uint32_t i=0;i<24;i++) { v["gTrees"][i]=m->trees[i]; v["gMaps"][i]=m->maps[i]; }
    m->trace->execute(c,uint3(output->getWidth(),output->getHeight(),1));
}
void NativeBrixelizer::traceDiagnostic(RenderContext* c, const ref<Scene>& scene, const ref<Texture>& output, uint32_t variant, const ref<Buffer>& workload, const ref<Buffer>& rays, bool diffuse, bool externalSecondary)
{
    FALCOR_CHECK(variant < 7, "Invalid diagnostic variant");
    if (!m->oracle || m->oracle->getWidth()!=output->getWidth() || m->oracle->getHeight()!=output->getHeight())
        m->oracle=m->device->createTexture2D(output->getWidth(),output->getHeight(),ResourceFormat::RGBA32Uint,1,1,nullptr,ResourceBindFlags::ShaderResource|ResourceBindFlags::UnorderedAccess);
    if (!m->witness || m->witness->getWidth()!=output->getWidth() || m->witness->getHeight()!=output->getHeight())
        m->witness=m->device->createTexture2D(output->getWidth(),output->getHeight(),ResourceFormat::R32Uint,1,1,nullptr,ResourceBindFlags::UnorderedAccess);
    if (!m->diagnostic[variant]) {
        ProgramDesc d; d.addShaderLibrary((std::filesystem::path(__FILE__).parent_path()/"NativeBrixelizerDiagnostic.cs.slang").string()).csEntry("main");
        DefineList defs; defs.add("ABLATION_VARIANT",std::to_string(variant>=5?0:variant)); defs.add("ABLATION_RECORD",variant==5?"1":"0");
        if(variant==6) defs.add("WORKLOAD_DIAGNOSTIC","1");
        m->diagnostic[variant]=ComputePass::create(m->device,d,defs,true);
    }
    auto pass=m->diagnostic[variant]; auto v=pass->getRootVar();
    v["Params"]["gFrameDim"]=uint2(output->getWidth(),output->getHeight());
    v["CameraCB"]["gCameraData"].setBlob(scene->getCamera()->getData());
    if (variant!=4) {
        FfxBrixelizerContextInfo info={}; check(ffxBrixelizerGetContextInfo(m->context.get(),&info));
        v["gContext"].setBlob(info);
        v["Params"]["gStart"]=m->config.startCascade+2*m->config.cascades; v["Params"]["gEnd"]=m->config.endCascade+2*m->config.cascades;
        v["Params"]["gSolveEpsilon"]=m->config.solveEpsilon;
        if (variant==2 || variant==3) v["Params"]["gDuplicateOffset"]=0.f;
        v["gAtlas"]=m->atlas; v["gBricks"]=m->bricks; v["gSampler"]=m->sampler;
        for(uint32_t i=0;i<24;i++) { v["gTrees"][i]=m->trees[i]; v["gMaps"][i]=m->maps[i]; }
        if(variant==1 || variant==5) v["gOracle"]=m->oracle;
        if(variant==3) v["gWitness"]=m->witness;
    }
    v["Params"]["gWorkloadDiffuse"]=diffuse?1u:0u;
    v["Params"]["gExternalSecondary"]=externalSecondary?1u:0u;
    v["gWorkloadRays"]=rays;
    if(variant==6) v["gWorkload"]=workload;
    v["gResult"]=output; pass->execute(c,uint3(output->getWidth(),output->getHeight(),1));
}
void NativeBrixelizer::clearDiagnosticBindings()
{
    // Compute vars retain UAV/SRV references even when the owning pass drops its buffers.
    for(auto& pass:m->diagnostic) pass=nullptr;
}
Properties NativeBrixelizer::statistics() const
{
    Properties p; uint32_t cached=0;for(const auto& pass:m->diagnostic) if(pass) cached++;
    p["diagnosticCachedPasses"]=cached;
    p["nativeFrames"]=m->frame; p["nativeExternalBytes"]=m->bytes; p["nativeScratchBytes"]=m->scratchBytes;
    p["nativeCreatedCascades"]=m->config.cascades*3; p["nativeQueryStartRaw"]=m->config.startCascade+2*m->config.cascades; p["nativeQueryEndRaw"]=m->config.endCascade+2*m->config.cascades;
    p["nativeBrickWorldSize"]=m->config.brickSize; p["nativeCellSpacing"]=m->config.brickSize/7.f;
    p["nativeFreeBricks"]=m->stats.contextStats.freeBricks; p["nativeBricksAllocated"]=m->stats.contextStats.brickAllocationsSucceeded;
    return p;
}
