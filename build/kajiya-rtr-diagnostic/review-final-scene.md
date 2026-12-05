# Final frozen scene/material review

Reviewed `revisions/final` at tool time2026-12-05 15:07:11 UTC. Read-only; implementation unchanged.

## Acceptance

For the default standalone diagnostic Sponza graph (Kajiya cache, RTDGI+RTR, no connected external directLighting input), the final scene/material changes have no remaining identified default-path blocker in this review. The frozen preview selects native Geomerics SH and defaults diffuse-candidate reuse off. Actual final suite and emissive fixture outcomes must be reported separately; this source review does not infer their results.

## Frozen/runtime agreement

All35 records in `revisions/final/hashes.json` independently match SHA256. All10 frozen shaders match the live diagnostic runtime files byte-for-byte. All14 frozen host source files match diagnostic source. Compared with R2, the scene bridge and texture helpers are unchanged, while stages and preview contain the declared final changes. The earlier R2 precision and cache RNG fixes remain present.

## Primary emissive light ownership

Final `rtr_stages.slang:45` reuses the existing Falcor emissive uniform sampler, its solid-angle PDF, and robust two-endpoint visibility construction. The same sampled light is evaluated for specular and diffuse response; sharing one light sample introduces correlation but does not duplicate the energy of either lobe.

Specular uses the native clamped GGX BRDF value times positive wi.z and Le/pdf. This avoids the former Falcor delta material evaluation returning zero. It then enters the demodulated RTR signal with `preintegrated_reflection_mult/preintegrated_reflection`; the final composite restores preintegrated_reflection, so the resulting specular energy contains the native multiple-scattering multiplier exactly once. Validation now clamps alpha to6e-4 as tracing already does, avoiding an inconsistent B roughness/cone on saved-path replay.

Diffuse direct uses albedo*cos/pi*Le/pdf*preintegrated_transmission_fraction. In the default FG graph, primary shading only owns analytic direct and surface emission; sampled emitters are excluded at B, so this newly added primary diffuse owner is necessary. It writes color and unfilteredColor and leaves diffuse-gather/indirect channels unchanged. This avoids silently calling it a newly gathered bounce. Default Sponza has no active emissive triangles, so this branch does not explain any change in default Sponza noise or brightness.

Tagged-emitter suppression at B remains consistent with native GbufferRaytrace path_length1. Primary NEE is an explicit Falcor bridge adaptation; it should not be described as an unchanged native pass execution sequence. The three requested emissive fixtures should validate sampled-emitter glossy, nearly/perfect reflective material, and diffuse ownership behavior, but they do not establish a high-spp radiometric match to PT.

## Nondefault direct-input issue, resolved during final review

Initial final review found that checking only !HAS_DIRECT_LIGHTING could suppress diffuse NEE when a texture was connected but not used. The parent corrected this to actual ownership: `usesExternalDirect=bool(HAS_DIRECT_LIGHTING)&&gUseRTXDI&&!gFinalGather`; diffuse NEE is enabled whenever direct lighting is permitted and that external owner is inactive. Independent readback confirms this expression in the final source, frozen generated shader and live runtime shader. Updated final hash manifest and shader/live comparison pass again. This specific ownership defect is resolved. The default no-input Sponza result is unaffected by the gate correction; emissive fixtures must compile and exercise this final implementation.

## Remaining supported boundaries

Triangle-mesh opaque reflection is covered by source inspection. Transmission/glass and exact delta transport remain outside scope; native alpha clamp6e-4 is retained. Alpha-tested intersections still use Falcor LOD0. Falcor F0/diffuse material conventions, normal orientation, texture sampler configuration, analytic light sets and emissive light sampling remain explicit bridge boundaries. Default source configuration is Geomerics SH and reuse0; environment variables may explicitly override reuse because preview uses setdefault. Motion/disocclusion, final raw nonfinite statistics and fixture results remain empirical suite checks, not consequences of static source acceptance.
