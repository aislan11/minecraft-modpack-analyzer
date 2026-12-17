/* MCA web engine, part 2: diagnostic rules (Portuguese text) and the analyze() entry point.
 * Port of src/modpack_analyzer/engine. Same rule IDs as the Python engine. */
(function (root) {
  "use strict";
  const M = root.MCA;
  const SEV = { critical: 0, high: 1, medium: 2, low: 3, informational: 4 };
  const CONF = { high: 0, medium: 1, low: 2 };
  const MAXEV = 400;

  // ------------------------------------------------------------------ context
  function makeCtx(docs, env, mods, jarMods) {
    const jarToMod = {}, mixinToMod = {};
    for (const m of [...jarMods, ...mods]) if (m.file) jarToMod[m.file.toLowerCase()] ??= m.id;
    for (const m of jarMods) for (const c of m.mixins || []) mixinToMod[c] ??= m.id;
    let exc = null;
    const ctx = {
      docs, env, mods, jarMods, jarToMod, mixinToMod, findings: [],
      *entries(problems) {
        for (const d of docs) for (const e of d.entries) if (!problems || e.level === null || e.level === "WARN" || e.level === "ERROR" || e.level === "FATAL") yield [d, e];
      },
      search(re, problems = true, limit = 200) {
        const out = [];
        for (const [d, e] of ctx.entries(problems)) {
          const cands = [[e.line, e.msg], ...e.extra.map((l, i) => [e.line + i + 1, l])];
          for (const [line, text] of cands) {
            const m = re.exec(text);
            if (m) { out.push({ d, e, line, text, m }); if (out.length >= limit) return out; }
          }
        }
        return out;
      },
      exceptions() {
        if (exc) return exc;
        exc = [];
        for (const [d, e] of ctx.entries(true)) {
          const parsed = M.parseExceptions([e.msg, ...e.extra]);
          parsed.forEach((x, i) => {
            const chain = [x];
            if (!x.cause) for (const n of parsed.slice(i + 1)) { if (!n.cause) break; chain.push(n); }
            exc.push({ d, e, x, chain });
          });
        }
        return exc;
      },
      ev(d, line, text) {
        text = (text || "").trim();
        if (text.length > MAXEV) text = text.slice(0, MAXEV - 1) + "…";
        return { source: d.path || d, line: line || null, text };
      },
      evm: (m) => ctx.ev(m.d, m.line, m.text),
      evx: (f) => ctx.ev(f.d, f.e.line + f.x.idx, M.header(f.x)),
    };
    return ctx;
  }
  const frames = (f) => f.chain.flatMap((x) => x.frames);
  const suspects = (ctx, fr) => M.strong(M.findSuspects(fr, ctx.jarToMod, ctx.mixinToMod));
  function who(s) {
    if (s.kind === "mod") return `o mod '${s.key}' (aparece no caminho do módulo no stack trace)`;
    if (s.kind === "jar") return s.mod ? `o mod '${s.mod}' (código do arquivo ${s.key})` : `o arquivo '${s.key}'`;
    if (s.kind === "mixin") return s.mod ? `o mod '${s.mod}' (o mixin ${s.key} alterou uma classe do stack trace)` : `o mixin '${s.key}'`;
    return `código do pacote Java '${s.key}' (não deu para ligar a um mod específico)`;
  }
  const label = (s) => s.mod || s.key;
  const D = (o) => ({ evidence: [], mods: [], ...o });

  const LIBS = [
    ["net.fabricmc.fabric.api.", "fabric-api", "Fabric API"], ["net.fabricmc.fabric.impl.", "fabric-api", "Fabric API"],
    ["dev.architectury.", "architectury", "Architectury API"], ["me.shedaniel.clothconfig2.", "cloth-config", "Cloth Config API"],
    ["me.shedaniel.autoconfig.", "cloth-config", "Cloth Config API"], ["software.bernie.geckolib.", "geckolib", "GeckoLib"],
    ["top.theillusivec4.curios.", "curios", "Curios API"], ["dev.emi.trinkets.", "trinkets", "Trinkets"], ["mezz.jei.", "jei", "JEI"],
    ["vazkii.patchouli.", "patchouli", "Patchouli"], ["com.terraformersmc.modmenu.", "modmenu", "Mod Menu"], ["baubles.api.", "baubles", "Baubles"],
    ["net.blay09.mods.balm.", "balm", "Balm"], ["fuzs.puzzleslib.", "puzzleslib", "Puzzles Lib"], ["dev.isxander.yacl3.", "yet_another_config_lib_v3", "YetAnotherConfigLib"],
    ["mod.azure.azurelib.", "azurelib", "AzureLib"], ["com.llamalad7.mixinextras.", "mixinextras", "MixinExtras"],
    ["kotlin.", "kotlin", "um provedor de Kotlin (Kotlin for Forge / Fabric Language Kotlin)"], ["org.spongepowered.asm.", "mixin", "a biblioteca Mixin"],
  ];
  const OWNERS = [["net.minecraft.", "Minecraft"], ["com.mojang.", "Minecraft"], ["net.minecraftforge.", "Forge"], ["net.neoforged.", "NeoForge"], ["net.fabricmc.loader.", "Fabric Loader"], ["net.fabricmc.api.", "Fabric Loader"], ["org.quiltmc.loader.", "Quilt Loader"], ["cpw.mods.", "ModLauncher"]];
  const lib = (c) => { c = c.replace(/\//g, "."); const l = LIBS.find(([p]) => c.startsWith(p)); return l ? [l[1], l[2]] : null; };
  const owner = (c) => { c = c.replace(/\//g, "."); const o = OWNERS.find(([p]) => c.startsWith(p)); return o ? o[1] : null; };
  const JAVA_HINT = "Instale o Java pedido (por exemplo Eclipse Temurin) e escolha-o nas configurações de Java do launcher. A maioria dos launchers baixa o Java certo sozinha.";

  // ------------------------------------------------------------------ rules
  const R = [];
  const rule = (id, order, fn) => R.push({ id, order, fn });

  rule("memory.out_of_memory", 50, (ctx) => {
    const out = [], kinds = {};
    for (const m of ctx.search(/java\.lang\.OutOfMemoryError(?::\s*([^\r\n]+))?/, false)) (kinds[(m.m[1] || "").trim()] ??= []).push(ctx.evm(m));
    for (const m of ctx.search(/Minecraft has run out of memory|^\s*Out of memory!?\s*$/, false)) (kinds["Java heap space"] ??= []).push(ctx.evm(m));
    const mem = ctx.env.memoryMb ? [{ source: ctx.env.sources.memoryMb || "ambiente", text: `Memória máxima configurada (-Xmx): ${ctx.env.memoryMb} MiB`, line: null }] : [];
    for (const [k, ev] of Object.entries(kinds)) {
      const l = k.toLowerCase();
      let t = "O jogo ficou sem memória", c = "Memória do Java (heap)", x = `O Java avisou OutOfMemoryError${k ? ` (${k})` : ""}: o jogo precisou de mais memória do que podia usar.`, s = [
        "Aumente a memória máxima do jogo no launcher (-Xmx). Modpacks grandes costumam precisar de 6 a 8 GB; pequenos, 3 a 4 GB.",
        "Não use mais que metade a dois terços da RAM do PC: o sistema, o driver de vídeo e o próprio Java também precisam de memória.",
        "Se continuar com memória suficiente, algum mod pode estar vazando memória: remova os mods adicionados por último e teste.",
      ];
      if (l.includes("metaspace")) { t = "O Java ficou sem Metaspace (memória de classes)"; c = "Metaspace do Java"; x = "Acabou a memória que guarda as classes carregadas. Acontece em modpacks enormes ou com limite -XX:MaxMetaspaceSize."; s = ["Remova ou aumente -XX:MaxMetaspaceSize nos argumentos da JVM.", "Use Java 64 bits."]; }
      else if (l.includes("direct buffer")) { t = "O Java ficou sem memória direta (buffers)"; c = "Memória direta do Java"; x = "Acabou a memória fora do heap usada por gráficos e rede."; s = ["Remova ou aumente -XX:MaxDirectMemorySize.", "Diminua distância de renderização, resolução de texturas e shaders."]; }
      else if (l.includes("native thread")) { t = "O Java não conseguiu criar uma nova thread"; c = "Sistema / threads"; x = "A JVM não conseguiu iniciar outra thread (limite do sistema ou mod criando threads sem parar)."; s = ["Feche outros programas e teste de novo.", "Veja nomes de threads perto do erro para achar o mod responsável."]; }
      out.push(D({ rule: "memory.out_of_memory", kind: "memória", title: t, severity: "critical", confidence: "high", status: "confirmed", component: c, explanation: x, steps: s, evidence: ev.concat(mem) }));
    }
    const nat = ctx.search(/There is insufficient memory for the Java Runtime Environment to continue|Native memory allocation \((?:malloc|mmap)\) failed/, false);
    if (nat.length) out.push(D({ rule: "memory.out_of_memory", kind: "memória", title: "O computador ficou sem memória para o Java", severity: "critical", confidence: "high", status: "confirmed", component: "Memória do sistema", explanation: "A própria JVM não conseguiu memória do sistema operacional: RAM + arquivo de paginação acabaram, ou o Java é 32 bits.", steps: ["Feche outros programas.", "Use Java 64 bits.", "Diminua o -Xmx se estiver perto ou acima da RAM livre.", "No Windows, deixe o arquivo de paginação ativado."], evidence: nat.map(ctx.evm).concat(mem) }));
    return out;
  });

  rule("java.version_mismatch", 50, (ctx) => {
    const out = [];
    for (const m of ctx.search(/UnsupportedClassVersionError: (\S+) has been compiled by a more recent version of the Java (?:Runtime|Environment) \(class file version ([\d.]+)\), this version of the Java Runtime only recognizes class file versions up to ([\d.]+)/, false, 20)) {
      const need = M.classFileToJava(+m.m[2]), have = M.classFileToJava(+m.m[3]), cls = m.m[1].replace(/\//g, "."), own = owner(cls);
      out.push(D({ rule: "java.version_mismatch", kind: "java", title: `Java ${have} é antigo demais: precisa do Java ${need} ou mais novo`, severity: "critical", confidence: "high", status: "confirmed", component: own || `código em ${cls.split(".").slice(0, -1).join(".")}`, explanation: `A classe ${cls} foi compilada para Java ${need}, mas o jogo está rodando no Java ${have}.` + (own ? "" : " A classe não é do Minecraft nem do loader: provavelmente um mod exige um Java mais novo que o resto do pack."), steps: [`Rode o jogo com Java ${need} ou mais novo.`, JAVA_HINT], evidence: [ctx.evm(m)] }));
    }
    for (const m of ctx.search(/UnsupportedClassVersionError: (\S+) ?: Unsupported major\.minor version (\d+)\.\d+/, false, 20)) {
      const need = M.classFileToJava(+m.m[2]);
      out.push(D({ rule: "java.version_mismatch", kind: "java", title: `Java antigo demais: precisa do Java ${need} ou mais novo`, severity: "critical", confidence: "high", status: "confirmed", component: owner(m.m[1]) || "Java", explanation: `Há código compilado para Java ${need}, mais novo que o Java do jogo.`, steps: [`Rode o jogo com Java ${need} ou mais novo.`, JAVA_HINT], evidence: [ctx.evm(m)] }));
    }
    const f112 = ctx.search(/class jdk\.internal\.loader\.ClassLoaders\$AppClassLoader cannot be cast to class java\.net\.URLClassLoader/, false, 5);
    if (f112.length) out.push(D({ rule: "java.version_mismatch", kind: "java", title: "Forge 1.12.2 (ou mais antigo) rodando no Java 9 ou mais novo", severity: "critical", confidence: "high", status: "confirmed", component: "Java", explanation: "Esse ClassCastException é o sintoma clássico do Forge 1.12.2 iniciado com Java 9+. Essas versões do Forge só funcionam com Java 8.", steps: ["Rode o jogo com Java 8 (64 bits).", JAVA_HINT], evidence: f112.map(ctx.evm) }));
    for (const m of ctx.search(/requires (.+?) of (?:mod )?(?:'[^']*' \(java\)|java), but only the wrong version is present: ([^!]+)!/, false, 5))
      out.push(D({ rule: "java.version_mismatch", kind: "java", title: `Um mod exige Java ${m.m[1]}`, severity: "critical", confidence: "high", status: "confirmed", component: "Java", explanation: `O loader avisa que um mod exige Java ${m.m[1]}, mas o instalado é ${m.m[2].trim()}.`, steps: [`Rode o jogo com Java ${m.m[1]}.`, JAVA_HINT], evidence: [ctx.evm(m)] }));
    if (out.length) return out;
    const env = ctx.env, run = M.javaMajor(env.java);
    if (run == null || !env.minecraft) return out;
    const ev = [{ source: env.sources.java || "ambiente", text: `Java: ${env.java}` }, { source: env.sources.minecraft || "ambiente", text: `Minecraft: ${env.minecraft}` }];
    const req = M.requiredJava(env.minecraft);
    if (req != null && run < req) out.push(D({ rule: "java.version_mismatch", kind: "java", title: `Minecraft ${env.minecraft} precisa do Java ${req}, mas foi detectado Java ${run}`, severity: "high", confidence: "medium", status: "hypothesis", component: "Java", explanation: `O Minecraft ${env.minecraft} exige Java ${req} ou mais novo; os logs mostram Java ${env.java}.`, steps: [`Rode o jogo com Java ${req} ou mais novo.`, JAVA_HINT], evidence: ev }));
    else if (env.loader === "forge" && ["1.12.2", "1.12.1", "1.12"].includes(env.minecraft) && run > 8) out.push(D({ rule: "java.version_mismatch", kind: "java", title: `Forge ${env.minecraft} rodando no Java ${run}`, severity: "medium", confidence: "medium", status: "hypothesis", component: "Java", explanation: "O Forge 1.12.2 só suporta oficialmente o Java 8.", steps: ["Rode o jogo com Java 8 (64 bits).", JAVA_HINT], evidence: ev }));
    return out;
  });

  // ---- dependencies
  const FORGE_DEP = /Mod ID: '([^']+)', Requested by: '([^']+)', Expected range: '([^']*)', Actual version: '([^']*)'/;
  const FORGE_REQ = /\bMod ([a-z][\w\-]*) requires ([a-z][\w\-]*) (\S.*?)\s*$/;
  const F112 = /MissingModsException: Mod ([\w\-.]+) \([^)]*\) requires \[(.+)\]\s*$/;
  const FT = "(?:mod '[^']*' \\(([^)]+)\\)|'[^']*' \\(([^)]+)\\)|([\\w\\-.]+))";
  const FH = "Mod '([^']*)' \\(([^)]+)\\) (\\S+) ";
  const FAB_MISS = new RegExp(FH + "requires (.+?) of " + FT + ", which is missing!");
  const FAB_WRONG = new RegExp(FH + "requires (.+?) of " + FT + ", but only the wrong version is present: ([^!]+)!");
  const FAB_INC = new RegExp(FH + "is incompatible with (.+?) of " + FT + ", but (?:it is present|only the wrong version is present|the wrong version is present): ([^!]+)!");
  const PLAT = new Set(["minecraft", "forge", "neoforge", "fabricloader", "fabric-loader", "quilt_loader", "java", "fml"]);
  const fdep = (m) => m[5] || m[6] || m[7] || "?";

  function missing(ctx, dep, req, range, m) {
    return D({ rule: "deps.missing", kind: "mod", title: `Falta o mod ${dep}`, severity: "critical", confidence: "high", status: "confirmed", component: dep, explanation: `O loader avisa que o mod '${req}' precisa de '${dep}'${range ? ` (${range})` : ""}, mas ele não está instalado. O jogo não abre até corrigir.`, steps: [`Instale o mod '${dep}'${range && range !== "*" && range !== "any version" ? ` (versão ${range})` : ""}, na versão feita para o seu Minecraft e loader.`, `Veja na página de download de '${req}' a lista de mods necessários.`, `Se você não queria '${req}', remover ele também resolve.`], evidence: [ctx.evm(m)], mods: [req] });
  }
  function mismatch(ctx, dep, req, range, actual, m) {
    const plat = PLAT.has(dep);
    return D({ rule: "deps.version_mismatch", kind: "mod", title: plat ? `O mod '${req}' exige outra versão de ${dep}` : `Versão errada de ${dep} (exigida por ${req})`, severity: "critical", confidence: "high", status: "confirmed", component: plat ? req : dep,
      explanation: plat ? `O loader avisa que '${req}' exige ${dep} ${range}, mas está instalado ${actual}.` : `O loader avisa que '${req}' precisa de '${dep}' ${range}, mas está instalada a versão ${actual}.`,
      steps: plat ? [`Baixe a versão de '${req}' feita para ${dep} ${actual}.`, `Ou troque o ${dep} para uma versão em ${range}, se o resto do pack suportar.`] : [`Instale uma versão de '${dep}' que atenda ${range}.`, `Ou use uma versão de '${req}' compatível com '${dep}' ${actual}.`],
      evidence: [ctx.evm(m)], mods: plat ? [req] : [req, dep] });
  }
  rule("deps.missing", 50, (ctx) => {
    const out = [];
    for (const m of ctx.search(FORGE_DEP, false)) if (m.m[4].toUpperCase() === "[MISSING]") out.push(missing(ctx, m.m[1], m.m[2], m.m[3], m));
    for (const m of ctx.search(FORGE_REQ, false)) if (`${m.e.msg}\n${m.e.extra.join("\n")}`.includes(`Currently, ${m.m[2]} is not installed`)) out.push(missing(ctx, m.m[2], m.m[1], m.m[3], m));
    for (const m of ctx.search(FAB_MISS, false)) { const d = fdep(m.m); if (d !== "java") out.push(missing(ctx, d, m.m[2], m.m[4], m)); }
    for (const m of ctx.search(F112, false)) for (const it of m.m[2].matchAll(/([\w\-.]+)(?:@([\[(][^\])]*[\])]))?/g)) out.push(missing(ctx, it[1], m.m[1], it[2] || "", m));
    return out;
  });
  rule("deps.version_mismatch", 50, (ctx) => {
    const out = [];
    for (const m of ctx.search(FORGE_DEP, false)) if (m.m[4].toUpperCase() !== "[MISSING]") out.push(mismatch(ctx, m.m[1], m.m[2], m.m[3], m.m[4], m));
    for (const m of ctx.search(FORGE_REQ, false)) {
      const current = `${m.e.msg}\n${m.e.extra.join("\n")}`.matchAll(/Currently, ([\w\-]+) is (?!not installed)(\S+)/g);
      const c = [...current].find((v) => v[1] === m.m[2]);
      if (c) out.push(mismatch(ctx, m.m[2], m.m[1], m.m[3], c[2], m));
    }
    for (const m of ctx.search(FAB_WRONG, false)) { const d = fdep(m.m); if (d !== "java") out.push(mismatch(ctx, d, m.m[2], m.m[4], m.m[8].trim(), m)); }
    for (const m of ctx.search(FAB_INC, false)) {
      const d = fdep(m.m), r = m.m[2];
      out.push(D({ rule: "deps.version_mismatch", kind: "mod", title: `'${r}' é declarado incompatível com '${d}'`, severity: "critical", confidence: "high", status: "confirmed", component: `${r} + ${d}`, explanation: `O autor de '${r}' declarou que ele não funciona com '${d}' ${m.m[4]}, e a versão ${m.m[8].trim()} está instalada.`, steps: [`Remova '${r}' ou '${d}'.`, `Ou instale uma versão de '${d}' fora de ${m.m[4]}, se existir.`], evidence: [ctx.evm(m)], mods: [r, d] }));
    }
    return out;
  });

  rule("mods.duplicate", 50, (ctx) => {
    const found = {}, sev = {};
    const add = (id, ev, s) => { (found[id] ??= []).push(ev); sev[id] = sev[id] == null ? s : (SEV[s] < SEV[sev[id]] ? s : sev[id]); };
    for (const re of [/Found a duplicate mod ([\w\-.]+) at \[([^\]]*)\]/, /Mod ID: '([^']+)' from mod files: (.+)$/, /(?:Mod ID '?([a-z][\w\-.]*)'? (?:is present multiple times|found in multiple mod files))|(?:[Dd]uplicate mod(?: ID)?:? '?([a-z][\w\-.]*)'?)/])
      for (const m of ctx.search(re, false)) { const id = m.m[1] || m.m[2]; if (id) add(id, ctx.evm(m), "critical"); }
    for (const m of ctx.search(/Found (\d+) mods for first modid ([\w\-.]+), selecting most recent/, false)) add(m.m[2], ctx.evm(m), "medium");
    const byId = {};
    for (const j of ctx.jarMods) if (j.file) (byId[j.id] ??= new Set()).add(j.file);
    for (const [id, files] of Object.entries(byId)) if (files.size > 1) add(id, { source: "pasta mods", text: `O mod '${id}' está em: ${[...files].sort().join(", ")}` }, "high");
    const steps = ["Abra a pasta mods e deixe só uma cópia desse mod (a mais nova para a sua versão do Minecraft).", "Procure cópias renomeadas como 'mod (1).jar', criadas ao baixar duas vezes.", "Alguns launchers atualizam mods adicionando arquivos novos: apague as versões antigas."];
    const out = Object.entries(found).map(([id, ev]) => D({ rule: "mods.duplicate", kind: "mod", title: `O mod '${id}' está instalado mais de uma vez`, severity: sev[id], confidence: "high", status: "confirmed", component: id, explanation: `Mais de um arquivo traz o mod '${id}'. ` + (sev[id] === "medium" ? "O Forge escolheu o mais novo e continuou, mas é melhor limpar." : "Loaders se recusam a carregar ou agem de forma imprevisível com mods duplicados."), steps, evidence: ev }));
    if (!out.length) { const g = ctx.search(/DuplicateModsFoundException|ModResolutionException: Duplicate/, false, 3); if (g.length) out.push(D({ rule: "mods.duplicate", kind: "mod", title: "O loader encontrou mods duplicados", severity: "critical", confidence: "high", status: "confirmed", component: "pasta mods", explanation: "O loader parou por mods duplicados, mas o trecho não diz quais.", steps, evidence: g.map(ctx.evm) })); }
    return out;
  });

  const CFG_REF = /(?<![\w.\-])([\w\-]+(?:\.[\w\-]+)*[.\-_]mixins?(?:\.[\w\-]+)*\.json|mixins\.[\w.\-]+\.json)/;
  rule("mixin.apply_failure", 50, (ctx) => {
    const cfgs = {};
    const get = (k) => (cfgs[k] ??= { ev: [], targets: new Set(), mod: null });
    for (const m of ctx.search(/Mixin apply (?:for mod ([\w\-.]+) )?failed ([\w.\-]+\.json):([\w.$]+)(?: from mod ([\w\-.]+))? -> ([\w.$\/]+)/)) {
      const c = get(m.m[2]); c.ev.push(ctx.evm(m)); c.targets.add(m.m[5].replace(/\//g, ".")); if (m.m[1] || m.m[4]) c.mod = m.m[1] || m.m[4];
    }
    for (const m of ctx.search(/Critical injection failure: (.+?) could not find any targets matching '([^']+)'(?: in ([\w.$\/]+))?/)) {
      const r = CFG_REF.exec(m.text), c = get(r ? r[1] : "(config de mixin desconhecida)");
      c.ev.push(ctx.evm(m)); if (m.m[3]) c.targets.add(m.m[3].replace(/\//g, "."));
    }
    if (!Object.keys(cfgs).length) for (const m of ctx.search(/MixinTransformerError|MixinApplyError|InvalidMixinException|InvalidInjectionException|MixinPrepareError|MixinTargetAlreadyLoadedException/, true, 20)) {
      if (m.e.level !== "ERROR" && m.e.level !== "FATAL") continue;
      const r = CFG_REF.exec(`${m.e.msg}\n${m.e.extra.join("\n")}`); get(r ? r[1] : "(config de mixin desconhecida)").ev.push(ctx.evm(m));
    }
    return Object.entries(cfgs).map(([cfg, c]) => {
      let comp, attr, conf;
      if (c.mod) { comp = c.mod; attr = `O loader atribui esse mixin ao mod '${c.mod}'.`; conf = "high"; }
      else if (ctx.mixinToMod[cfg]) { comp = ctx.mixinToMod[cfg]; attr = `Os metadados dos jars mostram que '${cfg}' é do mod '${comp}'.`; conf = "high"; }
      else { const g = M.guessMixinOwner(cfg); comp = g || cfg; attr = g ? `Pelo nome, '${cfg}' provavelmente é do mod '${g}' (não verificado).` : "Não deu para saber de qual mod é esse mixin; marque 'Ler metadados dos mods'."; conf = g ? "medium" : "low"; }
      const t = [...c.targets].slice(0, 3);
      return D({ rule: "mixin.apply_failure", kind: "mod", title: `Mixin falhou: ${cfg}`, severity: "high", confidence: conf, status: "confirmed", component: comp, explanation: `Um mixin (código que um mod injeta no Minecraft ou em outro mod) não pôde ser aplicado.${t.length ? ` Ele tentava alterar ${t.join(", ")}.` : ""} ${attr} Geralmente é versão errada do mod ou conflito com outro mod que mexe no mesmo código.`, steps: ["Atualize o mod dono do mixin para a versão mais nova do seu Minecraft.", "Se começou depois de adicionar um mod, remova esse mod e teste: dois mods podem estar mexendo no mesmo código.", "Confirme que o mod é para a sua versão exata do Minecraft."], evidence: c.ev, mods: conf === "high" ? [comp] : [] });
    });
  });

  // ---- class loading
  function missingClasses(ctx) {
    const p = {};
    for (const f of ctx.exceptions()) {
      if (f.e.level !== "ERROR" && f.e.level !== "FATAL") continue;
      const k = M.simple(f.x.type);
      if (k !== "ClassNotFoundException" && k !== "NoClassDefFoundError") continue;
      const m = /(?:Could not initialize class )?([A-Za-z_$][\w$]*(?:[.\/][A-Za-z_$][\w$]*)+)/.exec(f.x.msg);
      if (!m) continue;
      const cls = m[1].replace(/\//g, ".");
      const q = (p[cls] ??= { cls, kinds: new Set(), occ: [], init: false });
      q.kinds.add(k); q.occ.push(f); if (f.x.msg.startsWith("Could not initialize class")) q.init = true;
    }
    return Object.values(p);
  }
  function classDiag(ctx, id, q, label2) {
    const cls = q.cls, own = owner(cls), l = lib(cls);
    const s = suspects(ctx, q.occ.flatMap(frames));
    const whoTxt = s.length ? ` Quem pede essa classe: ${who(s[0])}.` : "";
    const rel = s.length && s[0].kind !== "package" ? [label(s[0])] : [];
    const ev = q.occ.map(ctx.evx), pkg = cls.split(".").slice(0, -1).join(".");
    if (q.init) return D({ rule: id, kind: "mod", title: `A classe ${cls} falhou ao inicializar antes`, severity: "high", confidence: "medium", status: "hypothesis", component: l ? l[1] : own || pkg, explanation: `'Could not initialize class' quer dizer que a classe existe, mas o código de inicialização dela quebrou antes. O erro real está mais acima no log (ExceptionInInitializerError).${whoTxt}`, steps: ["Procure mais acima no log por 'ExceptionInInitializerError' e corrija esse erro primeiro."], evidence: ev, mods: rel });
    if (l) return D({ rule: id, kind: "mod", title: `Falta uma classe de ${l[1]}: ${cls}`, severity: "high", confidence: "medium", status: "hypothesis", component: l[0], explanation: `O Java não achou ${cls} (${label2}). Esse pacote normalmente é de ${l[1]}, então ${l[1]} provavelmente está faltando ou é de outra versão.${whoTxt}`, steps: [`Instale ou atualize ${l[1]} para o seu Minecraft e loader.`, "Se já está instalado, confira se a versão é a que os outros mods pedem."], evidence: ev, mods: [l[0], ...rel] });
    if (own) return D({ rule: id, kind: "mod", title: `Um mod usa código do ${own} que não existe: ${cls}`, severity: "high", confidence: "medium", status: "hypothesis", component: rel[0] || own, explanation: `O Java não achou ${cls} (${label2}), que seria parte do ${own}. Um mod provavelmente foi feito para outra versão do Minecraft ou do loader.${whoTxt}`, steps: ["Confirme que todos os mods são da sua versão exata do Minecraft e do loader.", "Não misture mods de Forge, NeoForge e Fabric.", "Atualize ou remova o mod citado."], evidence: ev, mods: rel });
    return D({ rule: id, kind: "mod", title: `Classe não encontrada: ${cls}`, severity: "high", confidence: rel.length ? "medium" : "low", status: "hypothesis", component: rel[0] || pkg, explanation: `O Java não achou ${cls} (${label2}). Falta a biblioteca ou mod que traz essa classe, ou o mod que a usa é de outra versão.${whoTxt}`, steps: ["Veja na página do mod citado as bibliotecas necessárias.", `Pesquise o pacote '${pkg}' para descobrir qual mod o fornece.`], evidence: ev, mods: rel });
  }
  rule("classloading.class_not_found", 50, (ctx) => missingClasses(ctx).filter((q) => q.kinds.size === 1 && q.kinds.has("ClassNotFoundException")).map((q) => classDiag(ctx, "classloading.class_not_found", q, "ClassNotFoundException")));
  rule("classloading.no_class_def_found", 50, (ctx) => missingClasses(ctx).filter((q) => q.kinds.has("NoClassDefFoundError")).map((q) => classDiag(ctx, "classloading.no_class_def_found", q, "NoClassDefFoundError")));

  rule("linkage.no_such_member", 50, (ctx) => {
    const g = {};
    for (const f of ctx.exceptions()) if ((f.e.level === "ERROR" || f.e.level === "FATAL") && ["NoSuchMethodError", "NoSuchFieldError", "AbstractMethodError", "IncompatibleClassChangeError"].includes(M.simple(f.x.type))) (g[M.header(f.x)] ??= []).push(f);
    return Object.values(g).map((occ) => {
      const x = occ[0].x, mm = /'(?:\S+ )?([\w.$]+)\.([\w$<>]+)(?:\(([^)]*)\))?/.exec(x.msg) || /([\w.$\/]+)\.([\w$<>]+)(?:\(|:|$)/.exec(x.msg);
      const oc = mm ? mm[1].replace(/\//g, ".") : null, name = mm ? mm[2] : "?";
      const fr = occ.flatMap(frames), s = suspects(ctx, fr), caller = s[0];
      const op = oc && owner(oc), ol = oc && lib(oc);
      const ot = op ? `${op} (${oc})` : ol ? `${ol[1]} (${oc})` : oc || "outro componente";
      const callerFrame = fr.find((f) => !f.platform);
      const rel = caller && caller.kind !== "package" ? [label(caller)] : [];
      if (ol) rel.push(ol[0]);
      return D({ rule: "linkage.no_such_member", kind: "mod", title: `${M.simple(x.type)}: o código espera '${name}' em ${ot}`, severity: "high", confidence: caller ? "medium" : "low", status: "hypothesis", component: caller ? label(caller) : ol ? ol[0] : ot, explanation: `${caller ? who(caller) : "Um mod"} tentou usar '${name}' de ${ot}, mas essa versão não tem isso. Os dois foram feitos para versões diferentes um do outro: um está desatualizado ou é para outra versão do Minecraft/loader.`, steps: ["Atualize o mod que fez a chamada e a biblioteca/mod chamado, para versões compatíveis.", "Confirme que os dois são da sua versão exata do Minecraft e do loader.", "Se não der para atualizar, volte o mod que você atualizou por último."], evidence: occ.map(ctx.evx).concat(callerFrame ? [{ source: occ[0].d.path, text: `Quem chamou: ${callerFrame.raw}` }] : []), mods: rel });
    });
  });

  rule("loading.mod_failure", 50, (ctx) => {
    const pats = [
      [/Could not execute entrypoint stage '([\w\-]+)' due to errors, provided by '([\w\-.]+)'/, 2, "ao rodar o código de inicialização (entrypoint)"],
      [/LoaderExceptionModCrash: Caught exception from (.+?) \(([\w\-.]+)\)/, 2, "ao carregar"],
      [/Failed to create mod instance\. ModID: ([\w\-.]+)/, 1, "ao criar o mod (construtor)"],
      [/Caught exception during event ([\w.$]+) dispatch for modid ([\w\-.]+)/, 2, "ao tratar um evento de carregamento"],
      [/([^\t\[\]]+?) \(([\w\-.]+)\) encountered an error during the ([\w_]+) event phase/, 2, "numa fase de carregamento"],
      [/([^\t\[\]]+?) \(([\w\-.]+)\) has failed to load correctly/, 2, "ao carregar"],
    ];
    const by = {};
    for (const [re, gi, phase] of pats) for (const m of ctx.search(re, false)) {
      const mod = m.m[gi];
      if (["minecraft", "forge", "neoforge", "fml", "java"].includes(mod)) continue;
      (by[mod] ??= { ev: [], phase }).ev.push(ctx.evm(m));
    }
    const out = Object.entries(by).map(([mod, v]) => D({ rule: "loading.mod_failure", kind: "mod", title: `O mod '${mod}' falhou ao carregar`, severity: "critical", confidence: "high", status: "confirmed", component: mod, explanation: `O loader avisa que '${mod}' quebrou ${v.phase}. Isso mostra onde o crash aconteceu; o motivo está nas linhas 'Caused by' logo depois. Às vezes o mod é só vítima (por exemplo de uma dependência faltando).`, steps: [`Leia as linhas 'Caused by' abaixo da evidência.`, `Atualize '${mod}' para a versão mais nova do seu Minecraft e loader.`, `Remova '${mod}' (e mods que dependem dele) para confirmar.`, `Se continuar, reporte ao autor de '${mod}' com o log completo.`], evidence: v.ev, mods: [mod] }));
    if (!out.length) { const g = ctx.search(/Mod Loading has failed|LoadingFailedException|ModLoadingException|There was a severe problem during mod loading/, true, 5); if (g.length) out.push(D({ rule: "loading.mod_failure", kind: "mod", title: "O carregamento dos mods falhou", severity: "critical", confidence: "medium", status: "confirmed", component: "carregamento de mods", explanation: "O loader parou durante o carregamento, mas o trecho não diz qual mod.", steps: ["Veja o primeiro erro e 'Caused by' logo depois da evidência.", "Corrija primeiro dependências faltando."], evidence: g.map(ctx.evm) })); }
    return out;
  });

  rule("graphics.gpu_driver", 50, (ctx) => {
    const out = [];
    const libs = [[/\bnvoglv(?:64|32)\.dll\b|libnvidia-glcore\.so|libGLX_nvidia\.so/i, "NVIDIA"], [/\batio(?:6axx|glxx)\.dll\b|\bamdxc64\.dll\b|amdvlk/i, "AMD"], [/\big(?:\d{1,2}|xelp|75|4)icd(?:64|32)\.dll\b/i, "Intel"], [/\b(?:radeonsi|iris|i965|nouveau|swrast|zink)_dri\.so|libgallium/i, "Mesa (Linux)"]];
    for (const d of ctx.docs) if (d.kind === "jvm_crash") for (const e of d.entries) e.extra.forEach((l, i) => {
      const f = /^#\s+(?:C|j|J|V|v)\s+\[([^+\]]+)/.exec(l);
      if (!f) return;
      const v = libs.find(([re]) => re.test(f[1]));
      if (v) out.push(D({ rule: "graphics.gpu_driver", kind: "driver", title: `O jogo crashou dentro do driver de vídeo ${v[1]}`, severity: "critical", confidence: "high", status: "confirmed", component: `Driver de vídeo ${v[1]}`, explanation: `A JVM crashou em código nativo de ${f[1].trim()}, que é do driver de vídeo ${v[1]}. Geralmente é bug ou driver desatualizado, às vezes provocado por mod de renderização ou shader.`, steps: [`Atualize o driver ${v[1]} pelo site oficial (não só pelo Windows Update).`, "Se começou depois de atualizar o driver, volte para a versão anterior.", "Em notebook, faça o Java usar a placa de vídeo dedicada.", "Desative shaders e mods de renderização para testar."], evidence: [ctx.ev(d, e.line + i + 1, l)] }));
    });
    const nd = ctx.search(/Pixel format not accelerated|GDI Generic|Couldn't set pixel format|GLFW error (?:65542|65543)|The driver does not appear to support OpenGL|WGL: OpenGL profile requested but WGL_ARB_create_context_profile is unavailable/, false, 10);
    if (nd.length) out.push(D({ rule: "graphics.gpu_driver", kind: "driver", title: "Nenhum driver OpenGL funcionando", severity: "critical", confidence: "high", status: "confirmed", component: "Driver de vídeo", explanation: "O Minecraft não conseguiu OpenGL acelerado: driver ausente, muito antigo ou o jogo está usando o adaptador básico ('GDI Generic').", steps: ["Instale o driver oficial da sua placa (NVIDIA, AMD ou Intel).", "Em notebook com duas placas, faça o javaw.exe usar a de alto desempenho.", "Não rode por área de trabalho remota ou máquina virtual."], evidence: nd.map(ctx.evm) }));
    const vo = ctx.search(/GL_OUT_OF_MEMORY/, true, 5);
    if (vo.length) out.push(D({ rule: "graphics.gpu_driver", kind: "driver", title: "A placa de vídeo ficou sem memória (VRAM)", severity: "high", confidence: "medium", status: "confirmed", component: "Memória da placa de vídeo", explanation: "O OpenGL avisou GL_OUT_OF_MEMORY.", steps: ["Diminua distância de renderização, resolução de texturas e shaders.", "Feche outros programas que usam a GPU."], evidence: vo.map(ctx.evm) }));
    return out;
  });

  rule("graphics.rendering", 50, (ctx) => {
    const out = [];
    const sh = ctx.search(/(?:Failed to (?:compile|load|link) (?:shader|program)|Shader compilation failed|Could not compile shader|Failed to create shader rendering pipeline|\[Shaders\] Error compiling)/i, true, 10);
    if (sh.length) out.push(D({ rule: "graphics.rendering", kind: "renderização", title: "Um shader não compilou ou não carregou", severity: "medium", confidence: "medium", status: "confirmed", component: "Shaders / mod de renderização", explanation: "Shader packs e mods de renderização precisam de versões compatíveis entre si e com o driver.", steps: ["Desative o shader pack e teste.", "Atualize shader pack e mod de shader (Iris, OptiFine, Oculus) para versões compatíveis.", "Atualize o driver de vídeo."], evidence: sh.map(ctx.evm) }));
    for (const d of ctx.docs) {
      if (d.kind !== "crash_report" || !d.desc || !/^(Rendering|Tesselating|Tessellating|Batching|Ticking screen)/.test(d.desc)) continue;
      const ex = ctx.exceptions().filter((f) => f.d === d && !f.x.cause), s = suspects(ctx, ex.flatMap(frames));
      out.push(D({ rule: "graphics.rendering", kind: "renderização", title: `Crash ao renderizar (${d.desc})`, severity: "high", confidence: s.length ? "medium" : "low", status: "hypothesis", component: s.length ? label(s[0]) : "Renderização", explanation: "O jogo crashou enquanto desenhava algo na tela: mods de renderização em conflito, modelo/textura quebrada de um mod ou resource pack, ou driver." + (s.length ? ` O stack trace aponta para ${who(s[0])}.` : ""), steps: ["Tire resource packs e shaders e teste.", "Atualize mods de renderização (Sodium, Embeddium, Iris, OptiFine) e veja se são compatíveis.", "Atualize ou remova o mod citado."], evidence: [{ source: d.path, text: `Description: ${d.desc}` }, ...ex.slice(0, 1).map(ctx.evx)], mods: s.slice(0, 1).map(label) }));
    }
    return out;
  });

  rule("resources.missing_assets", 50, (ctx) => {
    const out = [];
    const ns = (id) => id.replace(/^#/, "").split(":")[0];
    const stitch = ctx.search(/StitcherException|Unable to fit: /, false, 5);
    const fit = ctx.search(/Unable to fit: ([\w.\-]+:[\w.\/\-]+)/, false, 5);
    const atlas = ctx.docs.filter((d) => d.kind === "crash_report" && d.desc && /^Stitching/.test(d.desc));
    if (stitch.length || atlas.length) {
      const n = fit.map((m) => ns(m.m[1]));
      out.push(D({ rule: "resources.missing_assets", kind: "textura", title: "Texturas grandes demais para a placa de vídeo (atlas de texturas)", severity: "critical", confidence: "high", status: "confirmed", component: n[0] || "Resource pack / texturas", explanation: "O jogo não conseguiu montar o atlas de texturas: há texturas demais ou grandes demais para o tamanho máximo da sua placa de vídeo." + (n.length ? ` A primeira que não coube é do namespace '${n[0]}'.` : ""), steps: ["Use um resource pack de resolução menor (por exemplo 16x/32x em vez de 128x/512x).", "Desative resource packs e teste.", "Diminua o 'Mipmap Levels' nas opções de vídeo."], evidence: [...stitch.map(ctx.evm), ...atlas.map((d) => ({ source: d.path, text: `Description: ${d.desc}` }))] }));
    }
    const miss = ctx.search(/(?:Unable to load model: '?([\w.\-]+:[\w.\/\-#=,]+)'?(?: referenced from: ([\w.\-]+):)?|Missing textures in model ([\w.\-]+:[\w.\/\-#=,]+)|Using missing texture, unable to load ([\w.\-]+:[\w.\/\-]+)|Failed to load texture:? ([\w.\-]+:[\w.\/\-]+)|Exception loading blockstate definition: '?([\w.\-]+:[\w.\/\-]+)|Exception loading model for variant ([\w.\-]+:[\w.\/\-#=,]+)|Unable to parse metadata from ([\w.\-]+:[\w.\/\-]+))/, true, 500);
    if (miss.length) {
      const count = {};
      for (const m of miss) { const n = m.m[2] || ns(m.m.slice(1).find(Boolean) || "?"); count[n] = (count[n] || 0) + 1; }
      const top = Object.entries(count).sort((a, b) => b[1] - a[1]);
      out.push(D({ rule: "resources.missing_assets", kind: "textura", title: `${miss.length} textura(s)/modelo(s) com problema`, severity: "low", confidence: "high", status: "confirmed", component: top.length ? top[0][0] : "Recursos", explanation: `Algumas texturas ou modelos não carregaram (aparecem roxo e preto no jogo). Os namespaces normalmente são o ID do mod ou do resource pack; os mais afetados: ${top.slice(0, 5).map(([k, v]) => `${k} (${v})`).join(", ")}. Isso raramente crasha o jogo sozinho.`, steps: ["Atualize o mod ou resource pack cujo namespace aparece mais.", "Desative resource packs feitos para outra versão do Minecraft.", "Se o jogo funciona e nada parece errado, pode ignorar."], evidence: miss.slice(0, 5).map(ctx.evm) }));
    }
    return out;
  });

  rule("data.datapack", 50, (ctx) => {
    const out = [], ns = (id) => id.replace(/^#/, "").split(":")[0];
    const parse = ctx.search(/(?:Couldn't parse data file ([\w.\-]+:[\w.\/\-]+)|Parsing error loading recipe ([\w.\-]+:[\w.\/\-]+)|Couldn't load tag (#?[\w.\-]+:[\w.\/\-]+) as it is missing following references|Couldn't parse (?:loot table|element|advancement) ([\w.\-]+:[\w.\/\-]+)|Failed to load function ([\w.\-]+:[\w.\/\-]+))/, true, 500);
    const unk = ctx.search(/Unknown registry key in ResourceKey\[([^\]]+)\]: ([\w.\-]+:[\w.\/\-]+)/, false, 50);
    const fatal = ctx.search(/Failed to load datapacks, can't proceed with server load|Errors in currently selected data packs prevented the world from loading|Failed to load data packs/, false, 5);
    if (fatal.length || unk.length) {
      const inv = [...new Set(unk.map((m) => ns(m.m[2])))].sort();
      out.push(D({ rule: "data.datapack", kind: "datapack", title: "Os datapacks não carregaram, então o mundo não abriu", severity: fatal.length ? "critical" : "high", confidence: fatal.length ? "high" : "medium", status: "confirmed", component: inv.length === 1 ? inv[0] : "Datapacks", explanation: "O Minecraft não conseguiu carregar os data packs do mundo (que incluem dados de mods). Costuma acontecer depois de remover ou atualizar um mod de geração de mundo." + (inv.length ? ` Chaves desconhecidas do(s) namespace(s): ${inv.join(", ")}.` : ""), steps: ["Faça backup do mundo antes de mudar qualquer coisa.", "Se removeu ou atualizou um mod, volte a versão anterior e teste.", "Veja a pasta 'datapacks' do mundo por datapacks de outra versão."], evidence: [...fatal, ...unk].map(ctx.evm) }));
    }
    if (parse.length) {
      const c = {};
      for (const m of parse) { const n = ns(m.m.slice(1).find(Boolean)); c[n] = (c[n] || 0) + 1; }
      const top = Object.entries(c).sort((a, b) => b[1] - a[1]);
      out.push(D({ rule: "data.datapack", kind: "datapack", title: `${parse.length} arquivo(s) de dados não carregaram (receitas, tags...)`, severity: fatal.length ? "medium" : "low", confidence: "high", status: "confirmed", component: top[0][0], explanation: `Receitas, tags ou outros dados não foram lidos. Mais afetados: ${top.slice(0, 5).map(([k, v]) => `${k} (${v})`).join(", ")}. Muitas vezes é inofensivo (receitas de mods opcionais não instalados).`, steps: ["Se o jogo funciona e nada falta, pode ignorar.", "Se faltam receitas ou itens, atualize o mod/datapack do namespace mais citado.", "Confira scripts KubeJS/CraftTweaker e datapacks."], evidence: parse.slice(0, 5).map(ctx.evm) }));
    }
    return out;
  });

  rule("registry.conflict", 50, (ctx) => {
    const out = [], ns = (id) => id.split(":")[0];
    for (const re of [/The name ([\w.\-]+:[\w.\/\-]+) has been registered twice/, /Adding duplicate (?:key|value) '?(?:ResourceKey\[[^ \]]+ \/ )?([\w.\-]+:[\w.\/\-]+)\]?'? to registry/])
      for (const m of ctx.search(re, false, 20)) out.push(D({ rule: "registry.conflict", kind: "mod", title: `'${m.m[1]}' foi registrado duas vezes`, severity: "critical", confidence: "high", status: "confirmed", component: ns(m.m[1]), explanation: `Dois registros usaram o mesmo ID '${m.m[1]}'. O namespace '${ns(m.m[1])}' geralmente é o mod responsável (mod duplicado, dois mods com o mesmo ID, ou bug).`, steps: [`Veja se '${ns(m.m[1])}' está instalado duas vezes.`, `Atualize '${ns(m.m[1])}'.`], evidence: [ctx.evm(m)], mods: [ns(m.m[1])] }));
    const fr = ctx.search(/Registry is already frozen(?: \(trying to add key ([^)]+)\))?/, false, 10);
    if (fr.length) {
      const f = ctx.exceptions().find((x) => x.x.msg.includes("already frozen")), s = f ? suspects(ctx, frames(f)) : [];
      out.push(D({ rule: "registry.conflict", kind: "mod", title: "Um mod registrou conteúdo depois dos registros serem travados", severity: "critical", confidence: s.length ? "medium" : "low", status: "confirmed", component: s.length ? label(s[0]) : "Registros", explanation: "O Minecraft trava os registros depois de carregar; algo tentou adicionar conteúdo tarde demais. É bug de mod ou mod para outra versão do loader." + (s.length ? ` O stack trace aponta para ${who(s[0])}.` : ""), steps: ["Atualize o mod citado.", "Confirme que ele é para a sua versão exata do loader."], evidence: fr.map(ctx.evm), mods: s.slice(0, 1).map(label) }));
    }
    for (const m of ctx.search(/Registry Object not present: ([\w.\-]+:[\w.\/\-]+)/, true, 20)) out.push(D({ rule: "registry.conflict", kind: "mod", title: `Objeto de registro ausente: ${m.m[1]}`, severity: "high", confidence: "medium", status: "hypothesis", component: ns(m.m[1]), explanation: `Algo tentou usar '${m.m[1]}' antes de ser registrado ou depois de falhar. Procure erros anteriores de '${ns(m.m[1])}'.`, steps: [`Procure erros anteriores de '${ns(m.m[1])}' no log.`, `Atualize '${ns(m.m[1])}' e os mods que dependem dele.`], evidence: [ctx.evm(m)], mods: [ns(m.m[1])] }));
    const un = ctx.search(/Unidentified mapping from registry ([\w.\-:]+)/, true, 10);
    if (un.length) out.push(D({ rule: "registry.conflict", kind: "mod", title: "O mundo tem conteúdo de mods que não estão mais instalados", severity: "medium", confidence: "medium", status: "confirmed", component: "Mundo salvo", explanation: "O mundo tem blocos/itens que os mods atuais não fornecem; abrir pode apagar esse conteúdo.", steps: ["Faça backup do mundo antes de abrir.", "Reinstale os mods removidos se quiser manter o conteúdo."], evidence: un.map(ctx.evm) }));
    return out;
  });

  function crashExceptions(ctx) {
    const top = ctx.exceptions().filter((f) => !f.x.cause);
    const cr = top.filter((f) => f.d.kind === "crash_report");
    return cr.length ? cr : top.filter((f) => f.e.level === "FATAL" && f.d.kind !== "jvm_crash");
  }
  const rootCause = (chain) => { let c = chain[0]; for (const x of chain.slice(1)) { if (!x.cause) break; c = x; } return c; };

  rule("performance.tick_watchdog", 50, (ctx) => {
    const hits = ctx.search(/\b(?:Watchdog detected that a single server tick took \d+(?:\.\d+)? seconds|A single server tick took \d+(?:\.\d+)? seconds \(should be max [\d.]+\))/i, true, 5);
    if (!hits.length) return [];
    return [D({ rule: "performance.tick_watchdog", kind: "desempenho", title: "O watchdog detectou um tick travado", severity: "critical", confidence: "high", status: "confirmed", component: "Tick do servidor", explanation: "O watchdog avisou que um tick do servidor demorou mais que o limite. Isso comprova a travada, mas não identifica sua causa nem aponta um mod como culpado.", steps: ["Guarde o crash report completo e as linhas anteriores do latest.log.", "Se o lag se repetir, registre o desempenho do servidor durante a travada e compare várias amostras.", "Teste alterações em uma cópia de segurança do mundo."], evidence: hits.map(ctx.evm) })];
  });

  rule("crash.stack_trace_suspects", 90, (ctx) => {
    const out = [];
    for (const f of crashExceptions(ctx).slice(0, 3)) {
      const fr = frames(f), s = suspects(ctx, fr);
      if (!s.length) continue;
      const b = s[0], cause = rootCause(f.chain);
      const ev = [ctx.evx(f), ...fr.filter((x) => !x.platform).slice(0, 3).map((x) => ({ source: f.d.path, text: x.raw }))];
      out.push(D({ rule: "crash.stack_trace_suspects", kind: "mod", title: `O stack trace do crash envolve ${label(b)}`, severity: "medium", confidence: (b.kind === "mod" || b.kind === "jar") && s.length === 1 ? "medium" : "low", status: "hypothesis", component: label(b), explanation: `O crash (${M.simple(cause.type)}) passou por ${who(b)}, ${b.count} vez(es).` + (s.length > 1 ? ` Também aparecem: ${s.slice(1, 4).map(who).join("; ")}.` : "") + " Aparecer no stack trace mostra que o código estava rodando no crash, não que ele causou: outro mod pode ter passado dados ruins.", steps: [`Atualize ${label(b)}.`, `Remova ${label(b)} (e o que depende dele) temporariamente e teste.`, "Se continuar, teste os outros citados do mesmo jeito."], evidence: ev, mods: s.slice(0, 4).map(label) }));
    }
    for (const d of ctx.docs) {
      const t = (d.suspected || "").trim();
      if (!t || t.toUpperCase().startsWith("NONE")) continue;
      const first = t.split("\n")[0], m = /\(([^)]+)\)/.exec(first);
      out.push(D({ rule: "crash.stack_trace_suspects", kind: "mod", title: `O loader suspeita de: ${first}`, severity: "medium", confidence: "medium", status: "hypothesis", component: m ? m[1] : first, explanation: "O crash report traz uma linha 'Suspected Mods' escrita pelo próprio loader, baseada no stack trace. É uma pista útil, não prova.", steps: ["Atualize o mod suspeito e teste.", "Se continuar, reporte ao autor com o crash report."], evidence: [{ source: d.path, text: "Suspected Mods: " + t.replace(/\n/g, " | ").slice(0, 390) }], mods: m ? [m[1]] : [] }));
    }
    return out;
  });

  rule("crash.unclassified", 100, (ctx) => {
    if (ctx.findings.some((d) => d.rule !== "crash.stack_trace_suspects" && SEV[d.severity] <= SEV.high)) return [];
    const cr = crashExceptions(ctx), jvm = ctx.docs.filter((d) => d.kind === "jvm_crash");
    if (!cr.length && !jvm.length) return [];
    const ev = ctx.docs.filter((d) => d.desc).map((d) => ({ source: d.path, text: `Description: ${d.desc}` }));
    for (const f of cr.slice(0, 2)) { const c = rootCause(f.chain); ev.push(ctx.ev(f.d, f.e.line + c.idx, M.header(c))); }
    for (const d of jvm) ev.push({ source: d.path, text: d.entries[0].msg });
    return [D({ rule: "crash.unclassified", kind: "desconhecido", title: "O jogo crashou, mas o MCA não reconheceu a causa", severity: "high", confidence: "low", status: "hypothesis", component: "Desconhecido", explanation: "O crash não bate com nenhum padrão conhecido. A evidência mostra a descrição e o 'Caused by' mais profundo, que é o melhor ponto de partida.", steps: ["Leia o 'Caused by' mais profundo: ele costuma citar a classe ou recurso que falhou.", "Se mudou mods recentemente, desfaça e teste.", "Senão, remova metade dos mods (mantendo dependências), teste e repita com a metade que crasha."], evidence: ev })];
  });

  // ------------------------------------------------------------------ analyze
  function normalise(t) {
    return t.replace(/[A-Za-z]:[\\/][^\s'"]+|\/[^\s'"]+\/[^\s'"]+/g, "<path>").replace(/\b(?:0x)?[0-9a-fA-F]{8,}\b/g, "<hex>").replace(/\d+/g, "#").replace(/\s+/g, " ").trim().slice(0, 200);
  }

  function analyze(files, jarMods, opts) {
    opts = opts || {};
    const docs = [], notes = [];
    for (const f of files) {
      const d = M.parseText(f.name, f.text);
      if (!d) { notes.push(`${f.name}: ignorado (não é texto).`); continue; }
      docs.push(d);
    }
    jarMods = jarMods || [];
    const prio = { crash_report: 0, latest_log: 1, debug_log: 2 };
    const env = { loader: "unknown", sources: {} };
    for (const d of [...docs].sort((a, b) => (prio[a.kind] ?? 3) - (prio[b.kind] ?? 3)))
      for (const [k, v] of Object.entries(d.env)) {
        if (k === "sources") continue;
        if (k === "loader") { if (env.loader === "unknown" && v !== "unknown") { env.loader = v; env.sources.loader = d.env.sources.loader || d.path; } }
        else if (env[k] == null && v != null) { env[k] = v; env.sources[k] = d.env.sources[k] || d.path; }
      }
    if (jarMods.length && env.modCount == null) { env.modCount = jarMods.length; env.sources.modCount = "pasta mods"; }
    const seen = new Set(), mods = [];
    for (const d of [...docs].sort((a, b) => (a.kind === "crash_report" ? 0 : 1) - (b.kind === "crash_report" ? 0 : 1))) for (const m of d.mods) { const k = m.id + "|" + m.version; if (!seen.has(k)) { seen.add(k); mods.push(m); } }
    const ctx = makeCtx(docs, env, mods, jarMods);
    const merged = new Map();
    for (const r of [...R].sort((a, b) => a.order - b.order || a.id.localeCompare(b.id))) {
      let res = [];
      try { res = r.fn(ctx); } catch (e) { notes.push(`A regra '${r.id}' falhou internamente (${e.message}).`); }
      for (const d of res) {
        const key = d.rule + "|" + String(d.component).toLowerCase() + "|" + d.title;
        if (merged.has(key)) { const x = merged.get(key); x.evidence.push(...d.evidence); for (const m of d.mods) if (!x.mods.includes(m)) x.mods.push(m); }
        else { merged.set(key, d); ctx.findings.push(d); }
      }
    }
    const diagnoses = [...merged.values()];
    for (const d of diagnoses) { const s = new Set(); d.evidence = d.evidence.filter((e) => !s.has(e.text) && s.add(e.text)).slice(0, 8); }
    diagnoses.sort((a, b) => SEV[a.severity] - SEV[b.severity] || CONF[a.confidence] - CONF[b.confidence] || (a.status === "confirmed" ? 0 : 1) - (b.status === "confirmed" ? 0 : 1) || a.rule.localeCompare(b.rule));

    const lv = { WARN: 1, ERROR: 2, FATAL: 3 }, groups = new Map();
    for (const [d, e] of ctx.entries(true)) {
      if (!lv[e.level]) continue;
      const sig = normalise(e.msg); if (!sig) continue;
      const k = e.level + "|" + sig, g = groups.get(k);
      if (g) g.count++; else groups.set(k, { level: e.level, count: 1, line: e.line, source: d.path, example: e.msg.trim().slice(0, MAXEV) });
    }
    const errorGroups = [...groups.values()].sort((a, b) => lv[b.level] - lv[a.level] || b.count - a.count || a.line - b.line).slice(0, 30);
    const roots = [], rs = new Set();
    for (const f of [...ctx.exceptions()].sort((a, b) => (a.d.kind === "crash_report" ? 0 : 1) - (b.d.kind === "crash_report" ? 0 : 1) || (a.e.level === "FATAL" ? 0 : 1) - (b.e.level === "FATAL" ? 0 : 1))) {
      if (f.x.cause || (f.e.level !== "ERROR" && f.e.level !== "FATAL")) continue;
      const c = rootCause(f.chain), h = M.header(c);
      if (rs.has(h)) continue;
      rs.add(h);
      const fr = c.frames.find((x) => !x.platform) || c.frames[0];
      roots.push(ctx.ev(f.d, f.e.line + c.idx, fr ? `${h}\n    ${fr.raw}` : h));
      if (roots.length >= 5) break;
    }
    const counts = { files: docs.length, lines: 0, fatal: 0, errors: 0, warnings: 0 };
    for (const d of docs) { counts.lines += d.total; counts.fatal += d.counts.FATAL || 0; counts.errors += d.counts.ERROR || 0; counts.warnings += d.counts.WARN || 0; }
    const names = new Set(); for (const d of docs) for (const p of d.players) names.add(p);
    const red = M.redactor(opts.redact !== false, names);
    for (const d of diagnoses) { d.title = red(d.title); d.explanation = red(d.explanation); for (const e of d.evidence) e.text = red(e.text); }
    for (const e of roots) e.text = red(e.text);
    for (const g of errorGroups) g.example = red(g.example);
    for (const k of ["os", "javaVendor", "gpu"]) if (env[k]) env[k] = red(env[k]);
    for (const d of docs) for (const n of d.notes) notes.push(`${d.path}: ${n}`);
    return { env, diagnoses, roots, errorGroups, mods: mods.length ? mods : jarMods, docs: docs.map((d) => ({ path: d.path, kind: d.kind, lines: d.total, truncated: d.truncated })), counts, notes: notes.map(red), redacted: opts.redact !== false, ruleIds: R.map((r) => r.id) };
  }

  M.analyze = analyze;
  M.SEV = SEV;
})(typeof window !== "undefined" ? window : globalThis);
