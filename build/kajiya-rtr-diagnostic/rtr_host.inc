    // All diagnostic CPU translation units use the private class header.
    // Type-erased ownership keeps this execution-only state tied to the pass.
    {
        const char* setting = std::getenv("FALCOR_KAJIYA_RTR");
        const bool enabled = setting && std::string(setting) == "1" && mOptions.kajiya && mOptions.worldCache;
        struct RtrState {
            RayProgram bridge, lut, trace, validate, temporal, resolve, lighting, filter, cleanup, composite;
            ref<Buffer> ranking,scrambling,sobol;
            ref<Texture> packed, candidate[3], rng[2], radiance[2], origin[2], ray[2], normal[2], reservoir[2];
            ref<Texture> invalidity, resolved, rayLength[2], display[2], cleaned, brdfLut;
            ref<Sampler> sampler;
            ref<Program> pipelineGeneration;
            uint2 dim = uint2(0);
            uint64_t resets = ~uint64_t(0);
            uint32_t lastFrame = ~uint32_t(0);
            bool valid = false, lutReady = false;
            const Scene* scene = nullptr;
        };
        if (!mDiagnosticRTRState) mDiagnosticRTRState = std::make_shared<RtrState>();
        auto& r = *std::static_pointer_cast<RtrState>(mDiagnosticRTRState);
        if (!enabled) r.valid = false;
        if (enabled) {
            if (r.scene != mpScene.get() || r.pipelineGeneration.get() != k.bridge.program.get()) {
                r = RtrState{}; r.scene = mpScene.get(); r.pipelineGeneration = k.bridge.program;
                buildRayProgram(r.bridge, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrBridge");
                buildRayProgram(r.lut, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrLut");
                buildRayProgram(r.trace, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrTrace");
                buildRayProgram(r.validate, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrValidate");
                buildRayProgram(r.temporal, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrTemporal");
                buildRayProgram(r.resolve, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrResolve");
                buildRayProgram(r.lighting, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrSpecularLighting");
                buildRayProgram(r.filter, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrFilter");
                buildRayProgram(r.cleanup, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrCleanup");
                buildRayProgram(r.composite, "RenderPasses/RTXGIDDGI/RTXGIDDGI.rt.slang", "kjRtrComposite");
                Sampler::Desc sampler;
                sampler.setFilterMode(TextureFilteringMode::Linear, TextureFilteringMode::Linear, TextureFilteringMode::Point);
                sampler.setAddressingMode(TextureAddressingMode::Clamp, TextureAddressingMode::Clamp, TextureAddressingMode::Clamp);
                r.sampler = mpDevice->createSampler(sampler);
                auto loadTable = [&](const char* file) {
                    std::ifstream input(getRuntimeDirectory()/"rtr-data"/file,std::ios::binary|std::ios::ate);
                    FALCOR_CHECK(bool(input),"Missing native RTR Sobol table.");
                    const auto size=size_t(input.tellg());input.seekg(0);
                    std::vector<uint32_t> table(size/4);input.read(reinterpret_cast<char*>(table.data()),size);
                    return mpDevice->createStructuredBuffer(4u,uint32_t(table.size()),ResourceBindFlags::ShaderResource,MemoryType::DeviceLocal,table.data());
                };
                r.ranking=loadTable("ranking.bin");r.scrambling=loadTable("scrambling.bin");r.sobol=loadTable("sobol.bin");
            }
            if (any(r.dim != k.dim)) {
                r.dim = k.dim; r.valid = false;
                const auto flags = ResourceBindFlags::ShaderResource | ResourceBindFlags::UnorderedAccess;
                auto tex = [&](uint2 size, ResourceFormat fmt) { return mpDevice->createTexture2D(size.x,size.y,fmt,1,1,nullptr,flags); };
                r.packed = tex(k.dim,ResourceFormat::RGBA32Float);
                r.candidate[0] = tex(half,ResourceFormat::RGBA16Float);
                r.candidate[1] = tex(half,ResourceFormat::RGBA16Float);
                r.candidate[2] = tex(half,ResourceFormat::RGBA8Snorm);
                for (uint32_t i=0;i<2;++i) {
                    r.rng[i] = tex(half,ResourceFormat::R32Uint);
                    r.radiance[i] = tex(half,ResourceFormat::RGBA16Float);
                    r.origin[i] = tex(half,ResourceFormat::RGBA32Float);
                    r.ray[i] = tex(half,ResourceFormat::RGBA16Float);
                    r.normal[i] = tex(half,ResourceFormat::RGBA16Float);
                    r.reservoir[i] = tex(half,ResourceFormat::RG32Uint);
                    r.rayLength[i] = tex(k.dim,ResourceFormat::RG16Float);
                    r.display[i] = tex(k.dim,ResourceFormat::RGBA16Float);
                }
                r.invalidity = tex(half,ResourceFormat::R8Unorm);
                r.resolved = tex(k.dim,ResourceFormat::R11G11B10Float);
                r.cleaned = tex(k.dim,ResourceFormat::R11G11B10Float);
                r.brdfLut = tex(uint2(64),ResourceFormat::RGBA16Float);
                r.lutReady = false;
            }
            if (!r.valid || r.resets != k.resets || r.lastFrame+1u != k.frame) {
                for (uint32_t i=0;i<2;++i) {
                    for (const auto& tex : {r.radiance[i],r.origin[i],r.ray[i],r.normal[i],r.rayLength[i],r.display[i]}) context->clearTexture(tex.get());
                    context->clearUAV(r.rng[i]->getUAV().get(),uint4(0));
                    context->clearUAV(r.reservoir[i]->getUAV().get(),uint4(0));
                }
                context->clearTexture(r.invalidity.get()); r.valid = false; r.resets=k.resets;
            }
            const uint32_t write=k.ping,read=k.ping^1u;
            auto run = [&](RayProgram& pass, uint2 size) {
                bindRayProgram(pass,data);
                auto root=pass.compute?pass.compute->getRootVar():pass.vars->getRootVar();
                // Optional raw-stage diagnostic tap, independent of ReSTIR mode.
                auto debugOutput=root.findMember("gRestirDebug");
                if (debugOutput.isValid()) debugOutput=data.getTexture("restirDebug");
                auto cb=root["KajiyaRTRCB"];
                cb["gRtrInvProjection"]=inverse(mpScene->getCamera()->getProjMatrix());
                cb["gRtrInvView"]=inverse(mpScene->getCamera()->getViewMatrix());
                cb["gRtrPrevInvView"]=inverse(k.previousView);
                cb["gRtrHistoryValid"]=uint32_t(r.valid && k.valid);
                const char* reuseSetting=std::getenv("FALCOR_KAJIYA_RTR_REUSE_DIFFUSE");
                cb["gRtrReuseDiffuse"]=uint32_t(!reuseSetting || std::string(reuseSetting)!="0");
                root["gRtrPacked"]=r.packed;
                root["gRtrCandidate0"]=r.candidate[0];root["gRtrCandidate1"]=r.candidate[1];root["gRtrCandidate2"]=r.candidate[2];
                root["gRtrRngOut"]=r.rng[write];root["gRtrRngHistory"]=r.rng[read];
                root["gRtrRadianceOut"]=r.radiance[write];root["gRtrRadianceHistory"]=r.radiance[read];
                root["gRtrOriginOut"]=r.origin[write];root["gRtrOriginHistory"]=r.origin[read];
                root["gRtrRayOut"]=r.ray[write];root["gRtrRayHistory"]=r.ray[read];
                root["gRtrNormalOut"]=r.normal[write];root["gRtrNormalHistory"]=r.normal[read];
                root["gRtrReservoirOut"]=r.reservoir[write];root["gRtrReservoirHistory"]=r.reservoir[read];
                root["gRtrInvalidity"]=r.invalidity;
                root["gRtrBrdfLutOut"]= &pass==&r.lut?r.brdfLut:ref<Texture>();
                root["gRtrBrdfLut"]= &pass==&r.lut?ref<Texture>():r.brdfLut;
                root["gRtrLinearSampler"]=r.sampler;
                root["gRtrRankingTile"]=r.ranking;root["gRtrScramblingTile"]=r.scrambling;root["gRtrSobol"]=r.sobol;
                root["gRtrRayLengthHistory"]=r.rayLength[read];
                root["gRtrDisplayHistory"]=r.display[read];
                root["gRtrResolved"]= (&pass==&r.resolve||&pass==&r.lighting)?r.resolved:ref<Texture>();
                root["gRtrResolveInput"]= (&pass==&r.filter||&pass==&r.composite)?r.resolved:ref<Texture>();
                root["gRtrRayLengthOut"]= &pass==&r.resolve?r.rayLength[write]:ref<Texture>();
                root["gRtrRayLengthInput"]= &pass==&r.filter?r.rayLength[write]:ref<Texture>();
                root["gRtrDisplayOut"]= &pass==&r.filter?r.display[write]:ref<Texture>();
                root["gRtrCleanupInput"]= (&pass==&r.cleanup||&pass==&r.composite)?r.display[write]:ref<Texture>();
                root["gRtrCleaned"]=r.cleaned;
                root["gKrtReprojection"]=ref<Texture>();
                root["gRtrReprojection"]=k.reprojection;
                if (pass.compute) {mpScene->bindShaderData(root["gScene"]);pass.compute->execute(context,uint3(size,1));}
                else mpScene->raytrace(context,pass.program.get(),pass.vars,uint3(size,1));
            };
            if (!r.lutReady) {run(r.lut,uint2(64));r.lutReady=true;}
            {FALCOR_PROFILE(context,"KajiyaRTRBridge");run(r.bridge,k.dim);}
            {FALCOR_PROFILE(context,"KajiyaRTRTrace");run(r.trace,half);}
            {FALCOR_PROFILE(context,"KajiyaRTRValidate");run(r.validate,(half+uint2(1))/2u);}
            {FALCOR_PROFILE(context,"KajiyaRTRTemporalReservoir");run(r.temporal,half);}
            {FALCOR_PROFILE(context,"KajiyaRTRResolve");run(r.resolve,k.dim);}
            if(mpScene->useEmissiveLights()) {FALCOR_PROFILE(context,"KajiyaRTRSpecularLighting");run(r.lighting,k.dim);}
            {FALCOR_PROFILE(context,"KajiyaRTRTemporalFilter");run(r.filter,k.dim);}
            {FALCOR_PROFILE(context,"KajiyaRTRSpatialCleanup");run(r.cleanup,k.dim);}
            {FALCOR_PROFILE(context,"KajiyaRTRComposite");run(r.composite,k.dim);}
            r.valid=true;r.lastFrame=k.frame;
        }
    }
