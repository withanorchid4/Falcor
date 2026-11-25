add_plugin(RayTraversalExperiment)
target_sources(RayTraversalExperiment PRIVATE
    RayTraversalExperiment.cpp RayTraversalExperiment.h RomaDirections.h
    Common.slang Build.cs.slang BuildROMA.cs.slang Trace.cs.slang Visualize.cs.slang
    Brixelizer.slang BuildBrixelizer.cs.slang LICENSE-AMD.txt
    SDF.slang DDA.slang HDDA.slang PackedHDDA.slang FastHDDA.slang ROMA.slang
)
target_source_group(RayTraversalExperiment "RenderPasses")
