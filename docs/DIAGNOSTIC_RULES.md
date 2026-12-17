# Diagnostic rules

Run `mca rules` to list the rules in your installed version. Every rule:

* reads parsed logs, crash reports, JVM error logs and (optionally) jar metadata;
* reports only what it finds evidence for, with the evidence attached;
* sets **status** to `confirmed` only when the game, loader or JVM stated the
  problem itself, and `hypothesis` when MCA infers it;
* never blames a mod just because its name appears somewhere.

Unless noted, rules only look at `WARN`, `ERROR` and `FATAL` records (plus
crash reports and JVM error logs). Many mods log harmless warnings while
probing for optional integrations; those are deliberately ignored.

| Rule ID | What it detects | Status | Typical severity |
| --- | --- | --- | --- |
| `memory.out_of_memory` | `OutOfMemoryError` (heap, GC overhead, Metaspace, direct buffers, threads); native allocation failures in `hs_err` logs | confirmed | critical |
| `java.version_mismatch` | `UnsupportedClassVersionError` (class-file version mapped to Java release); Forge 1.12.2 on Java 9+ (`AppClassLoader cannot be cast to URLClassLoader`); Fabric "requires version N of java"; detected Java older than Minecraft's requirement (1.12–1.21.x only) | confirmed / hypothesis (environment check) | critical / high |
| `deps.missing` | Forge/NeoForge `Mod ID: 'x', Requested by: 'y', ... Actual version: '[MISSING]'`; "Mod x requires y ... Currently, y is not installed"; Fabric "requires ... which is missing!"; Forge 1.12.2 `MissingModsException` | confirmed | critical |
| `deps.version_mismatch` | Forge/NeoForge dependency with wrong actual version (including mods built for another Minecraft version); Fabric "only the wrong version is present"; Fabric declared incompatibilities ("is incompatible with") | confirmed | critical |
| `mods.duplicate` | Forge "Found duplicate mods / Mod ID: 'x' from mod files"; Forge 1.12.2 "Found a duplicate mod"; Forge "Found N mods for first modid ... selecting most recent" (medium); the same mod ID declared by two jars in the `mods` folder | confirmed | critical / high / medium |
| `mixin.apply_failure` | "Mixin apply (for mod x) failed config.json:Mixin -> target"; "Critical injection failure"; mixin transformer errors at ERROR/FATAL. Owner: loader-reported mod, else jar metadata, else naming convention (marked unverified) | confirmed (failure) | high |
| `classloading.class_not_found` | `ClassNotFoundException` at ERROR/FATAL not already covered by `NoClassDefFoundError` | hypothesis | high |
| `classloading.no_class_def_found` | `NoClassDefFoundError`, including "Could not initialize class" (points to an earlier initialisation error) | hypothesis | high |
| `linkage.no_such_member` | `NoSuchMethodError`, `NoSuchFieldError`, `AbstractMethodError`, `IncompatibleClassChangeError`; names the calling mod from stack evidence | hypothesis | high |
| `loading.mod_failure` | Fabric "Could not execute entrypoint stage ... provided by 'x'"; Forge "Failed to create mod instance. ModID: x"; "Caught exception during event ... dispatch for modid x"; "x (id) encountered an error during the ... event phase"; "has failed to load correctly"; Forge 1.12.2 `LoaderExceptionModCrash`; generic "Mod Loading has failed" | confirmed | critical |
| `graphics.gpu_driver` | `hs_err` problematic frame inside NVIDIA/AMD/Intel/Mesa driver libraries; "Pixel format not accelerated", "GDI Generic", GLFW 65542/65543; `GL_OUT_OF_MEMORY` | confirmed | critical / high |
| `graphics.rendering` | Shader compile/link failures; crash reports whose description starts with "Rendering", "Tesselating", "Batching" or "Ticking screen" (suspects from the stack) | confirmed / hypothesis | medium / high |
| `data.datapack` | "Failed to load datapacks", "Errors in currently selected data packs", unknown worldgen registry keys; bulk recipe/tag/data parse errors grouped by namespace | confirmed | critical / low |
| `registry.conflict` | "The name x:y has been registered twice"; "Adding duplicate key ... to registry"; "Registry is already frozen"; "Registry Object not present"; "Unidentified mapping from registry" | confirmed / hypothesis | critical / high / medium |
| `resources.missing_assets` | Texture atlas failures (`StitcherException`, "Unable to fit", crash description "Stitching ...": textures too large for the GPU); missing textures, models, blockstates and texture metadata grouped by namespace ("Unable to load model ... referenced from" counts the referencing namespace) | confirmed | critical / low |
| `performance.tick_watchdog` | Explicit watchdog timeout for a server tick. Does not infer a mod culprit; ordinary 'Can't keep up!' warnings and parked worker threads do not trigger it | confirmed (stall only) | critical |
| `crash.stack_trace_suspects` | Mods referenced by module names (`TRANSFORMER/modid@version/`), jar names (`~[mod.jar]`) or mixin configs (`pl:mixin:APP:x.json`) in crash stack traces; the loader's own "Suspected Mods" line | hypothesis | medium |
| `crash.unclassified` | A crash with no specific finding of high severity: shows description and deepest `Caused by` | hypothesis | high |

## How suspects are identified

Stack frames are attributed to a component only through evidence printed in
the frame:

1. **Module path** (Forge/NeoForge 1.17+): `at TRANSFORMER/examplemod@1.0/...`
2. **Jar name**: `~[examplemod-1.0.jar%23123!/:?]` (mapped to a mod ID when a
   mod list or jar metadata is available).
3. **Mixin config** in the transformer list: `{pl:mixin:APP:examplemod.mixins.json:...}`.
4. Otherwise only the **Java package** is reported, explicitly not as a mod ID.

Frames from Java, Minecraft, the mod loaders and common libraries are ignored.
Event-dispatch libraries (Fabric API, Architectury, Kotlin language
providers) are never reported as the only suspect, because they appear in
many unrelated traces.

## Known library packages

When a missing class belongs to one of these packages, MCA names the library
that normally provides it (as a hypothesis): Fabric API (`net.fabricmc.fabric.api`),
Architectury, Cloth Config, GeckoLib, Curios, Trinkets, JEI, Patchouli,
Mod Menu, Baubles, Balm, Puzzles Lib, YetAnotherConfigLib, AzureLib,
MixinExtras, Kotlin language providers and the Mixin library. The table lives
in `src/modpack_analyzer/engine/rules/_helpers.py`.

## Adding a rule

1. Create or extend a module in `src/modpack_analyzer/engine/rules/`.
2. Subclass `Rule`, set `rule_id`, `title`, `summary`, implement
   `evaluate(ctx)` and decorate the class with `@register`.
3. Use `ctx.search(pattern)` for line patterns or `ctx.exceptions()` for parsed
   exception chains. Build evidence with `ctx.evidence_for(...)`.
4. Choose `Status.CONFIRMED` only when the log itself states the problem.
5. Add a synthetic fixture or inline log and tests for a positive case and a
   negative case in `tests/test_diagnostics.py`.
6. Document the rule in this file.
