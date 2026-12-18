include(${PROJECT_SOURCE_DIR}/cmake/rtxgi-ddgi.cmake)
include(${PROJECT_SOURCE_DIR}/cmake/sharc.cmake)

add_plugin(RTXGIDDGI)
target_sources(RTXGIDDGI PRIVATE
    CommonScaleDiagnostics.slangh
    AmdGI12Cache.cpp
    AmdGI12Shared.slangh
    AmdGI12Scene.slang
    AmdGI12ScreenProbes.slang
    AmdGI12Probe.cs.slang
    AmdGI12Gather.cs.slang
    AmdGI12HashGrid.slang
    AmdGI12Hash.cs.slang
    AmdGI12LightSampler.slang
    AmdGI12Light.cs.slang
    AmdGI12Trace.slang
    KajiyaRTDGI.cpp
    KajiyaRTDGI.slang
    KajiyaRTDGINativePacking.slang
    KajiyaRTDGINativeSampling.slang
    KajiyaCache.cpp
    KajiyaCache.slang
    KajiyaCache.cs.slang
    KajiyaTrace.slang
    SharcCache.cpp
    SharcCache.slang
    SharcCache.cs.slang
    SharcTrace.slang
    CacheResourceAccounting.cpp
    CacheQueryReplay.cpp
    CacheQueryReplay.cs.slang
    WorldCacheDenseEvaluate.cpp
    HashCacheDebug.cpp
    WorldCacheDenseEvaluate.cs.slang
    LumenWorldCache.cpp
    LumenWorldCache.slang
    WorldCacheAdaptive.slangh
    LumenWorldCache.cs.slang
    LumenWorldCacheScene.cs.slang
    WorldCacheSky.cs.slang
    LumenWorldCacheTrace.slang
    RTXGIDDGI.h
    RTXGIDDGI.cpp
    ProbeCubemapCompare.cs.slang
    ProbeCubemapCull.cs.slang
    ProbeCubemapIndirect.3d.slang
    PrecomputeProbePositions.cs.slang
    ProbeCubemap.cpp
    ProbeCubemap.3d.slang
    ProbeCubemapCommon.slang
    ProbeVisualization.cpp
    ProbeVisualization.cs.slang
    DDGIReconstruct.cpp
    DDGIReconstruct.h
    DDGIReconstruct.cs.slang
    ReSTIRGather.slang
    FixedDepthComparison.cpp
    FixedDepthComparison.slang
    LumenScreenProbeGather.cpp
    LumenScreenProbeGather.slang
    LumenShortRangeAO.slang
    ScreenProbeGather.slang
    UnifiedFinalGather.slang
    RTXGIDDGI.rt.slang
    WorldRadianceCache.rt.slang
    WorldRadianceCache.slang
    WorldRadianceCacheStress.slang
    WorldRadianceCache.cs.slang
    WorldRadianceCacheDebug.slang
    RTXGIConfig.slang
    ProbeBlending.cs.slang
    ProbeRelocation.cs.slang
    ProbeClassification.cs.slang
    SanitizeEnvironment.cs.slang
)
target_include_directories(RTXGIDDGI PRIVATE ${FALCOR_RTXGI_DDGI_DIR}/rtxgi-sdk/include)
target_compile_definitions(RTXGIDDGI PRIVATE RTXGI_COORDINATE_SYSTEM=2 RTXGI_DDGI_RESOURCE_MANAGEMENT=0)
target_copy_shaders(RTXGIDDGI RenderPasses/RTXGIDDGI)
target_source_group(RTXGIDDGI "RenderPasses")
target_sources(RTXGIDDGI PRIVATE ${FALCOR_RTXGI_DDGI_DIR}/rtxgi-sdk/src/Math.cpp)

# Preserve the SDK's directory layout: its HLSL includes shared C++/HLSL headers
# through relative paths. Do not rewrite or vendor the third-party sources.
add_custom_target(RTXGIDDGIShaders
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_SOURCE_DIR}/AmdGI12Shared.slangh" "${FALCOR_OUTPUT_DIRECTORY}/AMD-GI12-MIT-Notice.slangh"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${PROJECT_SOURCE_DIR}/external/kajiya/LICENSE-MIT" "${FALCOR_OUTPUT_DIRECTORY}/Kajiya-License-MIT.txt"
    COMMAND ${CMAKE_COMMAND} -E make_directory "${FALCOR_OUTPUT_DIRECTORY}/data/worldcache"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${PROJECT_SOURCE_DIR}/data/worldcache/ue_vec2_128x128x64.png" "${FALCOR_OUTPUT_DIRECTORY}/data/worldcache/ue_vec2_128x128x64.png"
    COMMAND ${CMAKE_COMMAND} -E copy_directory "${FALCOR_SHARC_DIR}/include" "${FALCOR_SHADER_OUTPUT_DIRECTORY}/SHARC"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${FALCOR_SHARC_DIR}/License.md" "${FALCOR_OUTPUT_DIRECTORY}/SHARC-License.md"
    COMMAND ${CMAKE_COMMAND} -E copy_directory
        "${FALCOR_RTXGI_DDGI_DIR}/rtxgi-sdk/shaders"
        "${FALCOR_SHADER_OUTPUT_DIRECTORY}/RTXGI/rtxgi-sdk/shaders"
    COMMAND ${CMAKE_COMMAND} -E copy_directory
        "${FALCOR_RTXGI_DDGI_DIR}/rtxgi-sdk/include"
        "${FALCOR_SHADER_OUTPUT_DIRECTORY}/RTXGI/rtxgi-sdk/include"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${FALCOR_RTXGI_DDGI_DIR}/License.txt"
        "${FALCOR_SHADER_OUTPUT_DIRECTORY}/RTXGI/License.txt"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${FALCOR_RTXGI_DDGI_DIR}/License.txt"
        "${FALCOR_OUTPUT_DIRECTORY}/RTXGI-DDGI-License.txt"
    COMMAND ${CMAKE_COMMAND}
        "-DSDK=${FALCOR_RTXGI_DDGI_DIR}"
        "-DOUTPUT=${FALCOR_SHADER_OUTPUT_DIRECTORY}/RTXGI/rtxgi-sdk/shaders/ddgi"
        -P "${PROJECT_SOURCE_DIR}/cmake/ddgi-probe-batch.cmake"
    COMMAND ${CMAKE_COMMAND}
        "-DSDK=${FALCOR_RTXGI_DDGI_DIR}"
        "-DOUTPUT=${FALCOR_SHADER_OUTPUT_DIRECTORY}/RTXGI/rtxgi-sdk/shaders/ddgi"
        -P "${PROJECT_SOURCE_DIR}/cmake/ddgi-tetrahedral.cmake"
    COMMENT "Deploying NVIDIA RTXGI-DDGI shaders and batch-update adaptations"
    VERBATIM
)
set_target_properties(RTXGIDDGIShaders PROPERTIES FOLDER "Misc")
add_dependencies(RTXGIDDGI RTXGIDDGIShaders)
# Exact pinned native LUT vendored in data/kajiya; no reference checkout required.
add_custom_command(TARGET RTXGIDDGIShaders POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory "${FALCOR_OUTPUT_DIRECTORY}/data/kajiya"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${PROJECT_SOURCE_DIR}/data/kajiya/LDR_RGBA_0.png"
        "${FALCOR_OUTPUT_DIRECTORY}/data/kajiya/LDR_RGBA_0.png"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${PROJECT_SOURCE_DIR}/data/kajiya/BlueNoise-CC0.txt"
        "${FALCOR_OUTPUT_DIRECTORY}/data/kajiya/BlueNoise-CC0.txt"
    VERBATIM)
