#pragma once
#include "Falcor.h"
#include "Utils/Properties.h"
#include <memory>

// SDK types are deliberately hidden from the pass and Falcor's public ABI.
class NativeBrixelizer
{
public:
    struct Config
    {
        float brickSize = 1.4f, solveEpsilon = .5f;
        uint32_t cascades = 8, startCascade = 0, endCascade = 7;
        uint32_t maxReferences = 32u << 20, triangleSwapBytes = 300u << 20, maxBricks = 1u << 14;
    };
    NativeBrixelizer(Falcor::ref<Falcor::Device> device, const Config& config);
    ~NativeBrixelizer();
    void update(Falcor::RenderContext*, const Falcor::ref<Falcor::Scene>&);
    void trace(Falcor::RenderContext*, const Falcor::ref<Falcor::Scene>&, const Falcor::ref<Falcor::Texture>&);
    // Opt-in diagnostics; official trace() remains unchanged.
    void traceDiagnostic(Falcor::RenderContext*, const Falcor::ref<Falcor::Scene>&, const Falcor::ref<Falcor::Texture>&, uint32_t variant, const Falcor::ref<Falcor::Buffer>& workload = nullptr, const Falcor::ref<Falcor::Buffer>& rays = nullptr, bool diffuse = false, bool externalSecondary = false);
    void clearDiagnosticBindings();
    Falcor::Properties statistics() const;
private:
    struct Impl;
    std::unique_ptr<Impl> m;
};
