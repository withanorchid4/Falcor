add_plugin(RayTraversalExperiment)
target_sources(RayTraversalExperiment PRIVATE
    RayTraversalExperiment.cpp RayTraversalExperiment.h RomaDirections.h
    GlobalBDF.h GlobalBDF.slang ExportGlobalGeometry.cs.slang BunnyDiagnostic.cs.slang
    Common.slang Build.cs.slang BuildROMA.cs.slang Trace.cs.slang Visualize.cs.slang ResultStatus.slang
    BuildBrickRomaHierarchy.cs.slang LICENSE-AMD.txt
    BrickRoma.slang BuildBrickRoma.cs.slang Workload.slang WorkloadRays.cs.slang SecondaryFixture.cs.slang
    SDF.slang DDA.slang HDDA.slang PackedHDDA.slang PackedHDDA_Legacy.slang BuildGodot.cs.slang GodotHDDAQA.cs.slang LICENSE-GODOT.txt
    GVDBHDDAQA.cs.slang GVDBSource.slang BuildGVDBSource.cs.slang GVDBSourceQA.cs.slang LICENSE-GVDB.txt
    FastHDDA.slang FastHDDA_VVGI.slang BuildVVGI.cs.slang VVGIHDDAQA.cs.slang ROMA.slang
)
set(FALCOR_NATIVE_BRIXELIZER_SDK "" CACHE PATH "FidelityFX SDK v1.1.4 root (optional native DX12 Brixelizer)")
if(FALCOR_NATIVE_BRIXELIZER_SDK AND WIN32)
    target_sources(RayTraversalExperiment PRIVATE NativeBrixelizer.cpp NativeBrixelizer.h NativeBrixelizer.cs.slang
        NativeBrixelizerDiagnostic.cs.slang NativeBrixelizerDiagnosticTrace.h)
    target_include_directories(RayTraversalExperiment PRIVATE "${FALCOR_NATIVE_BRIXELIZER_SDK}/sdk/include")
    target_compile_definitions(RayTraversalExperiment PRIVATE FALCOR_NATIVE_BRIXELIZER=1
        FALCOR_NATIVE_SDK_TRACE_HEADER="${FALCOR_NATIVE_BRIXELIZER_SDK}/sdk/include/FidelityFX/gpu/brixelizer/ffx_brixelizer_trace_ops.h")
    target_link_libraries(RayTraversalExperiment PRIVATE
        "${FALCOR_NATIVE_BRIXELIZER_SDK}/sdk/bin/ffx_sdk/ffx_brixelizer_x64.lib"
        "${FALCOR_NATIVE_BRIXELIZER_SDK}/sdk/bin/ffx_sdk/ffx_backend_dx12_x64.lib" d3d12 dxgi dxguid)
endif()
target_source_group(RayTraversalExperiment "RenderPasses")
