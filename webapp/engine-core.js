/* MCA web engine, part 1: parsing, environment, stack traces, privacy.
 * A JavaScript port of src/modpack_analyzer (parser/*, utils/*). Runs in the
 * browser and in Node (for tests). No DOM access, no network. */
(function (root) {
  "use strict";
  const MCA = (root.MCA = root.MCA || {});

  // ------------------------------------------------------------------ limits
  const LIMITS = { info: 20000, problems: 50000, extra: 400, crashLines: 200000, jvmLines: 5000 };
  const PROBLEM = new Set(["WARN", "ERROR", "FATAL"]);

  // ------------------------------------------------------------------ detection
  const HEADER = /^\[([^\]]{4,40})\]\s+\[([^\]]+?)\/(TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\](?:\s+\[([^\]]+)\])?(?:\s+\(([^)]+)\))?:?\s?(.*)$/;
  const SHORT = /^\[(\d{1,2}:\d{2}:\d{2})\s+(TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\]:?\s?(.*)$/;
  const LOG_HEAD = /^\[[^\]]{4,40}\]\s+\[[^\]]+\/(?:TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\]/;
  const CRASH_MARK = "---- Minecraft Crash Report ----";
  const JVM_MARK = "A fatal error has been detected by the Java Runtime Environment";

  function detectKind(name, head) {
    name = name.toLowerCase().split("/").pop();
    const first = (head.split(/\r?\n/).find((l) => l.trim()) || "");
    if (LOG_HEAD.test(first)) return name.startsWith("debug") ? "debug_log" : "latest_log";
    if (head.includes(CRASH_MARK)) return "crash_report";
    if (head.includes(JVM_MARK) || name.startsWith("hs_err_pid")) return "jvm_crash";
    if (name.startsWith("launcher_log")) return "launcher_log";
    if (name.startsWith("debug") && name.endsWith(".log")) return "debug_log";
    if (name.startsWith("latest") && name.endsWith(".log")) return "latest_log";
    if (head.split(/\r?\n/).slice(0, 50).some((l) => LOG_HEAD.test(l))) return "latest_log";
    return "unknown";
  }

  function javaMajor(v) {
    if (!v) return null;
    const m = /^\s*(\d+)(?:\.(\d+))?/.exec(v);
    if (!m) return null;
    const a = +m[1];
    return a === 1 && m[2] ? +m[2] : a;
  }
  const classFileToJava = (v) => (Math.floor(v) < 49 ? null : Math.floor(v) - 44);

  function requiredJava(mc) {
    const m = /^1\.(\d+)(?:\.(\d+))?$/.exec((mc || "").trim());
    if (!m) return null;
    const minor = +m[1], patch = +(m[2] || 0);
    if (minor >= 12 && minor <= 16) return 8;
    if (minor === 17) return 16;
    if (minor === 18 || minor === 19 || (minor === 20 && patch <= 4)) return 17;
    if ((minor === 20 && patch >= 5) || minor === 21) return 21;
    return null;
  }

  function memoryFlag(text) {
    const m = /-Xmx(\d+)([kKmMgGtT]?)\b/.exec(text);
    if (!m) return null;
    const f = { "": 1 / 1048576, k: 1 / 1024, m: 1, g: 1024, t: 1048576 }[m[2].toLowerCase()];
    return Math.floor(+m[1] * f);
  }

  const ENV_PATTERNS = [
    [/Loading Minecraft (\S+) with Fabric Loader (\S+)/, "fabric", 1, 2],
    [/Loading Minecraft (\S+) with Quilt Loader (\S+)/, "quilt", 1, 2],
    [/NeoForge mod loading, version ([^,\s]+), for MC ([^\s,]+)/, "neoforge", 2, 1],
    [/(?<!Neo)Forge mod loading, version ([^,\s]+), for MC ([^\s,]+)/, "forge", 2, 1],
    [/Forge Mod Loader version (\S+) for Minecraft (\S+)/, "forge", 2, 1],
    [/MinecraftForge v([\d.]+) Initialized/, "forge", 0, 1],
  ];
  const PLAYER = [/Setting user: ([A-Za-z0-9_]{2,16})\b/g, /--username[,=\s]+([A-Za-z0-9_]{2,16})\b/g];

  function players(text, set) {
    for (const re of PLAYER) for (const m of text.matchAll(re)) set.add(m[1]);
  }

  function setEnv(env, key, value, src) {
    if (value === null || value === undefined || value === "") return;
    if (key === "loader") {
      if (!env.loader || env.loader === "unknown") { env.loader = value; env.sources.loader = src; }
      return;
    }
    if (env[key] == null) { env[key] = value; env.sources[key] = src; }
  }

  function envFromLine(env, line, src) {
    if (/Minecraft|Forge|Quilt/.test(line)) {
      for (const [re, loader, mc, lv] of ENV_PATTERNS) {
        const m = re.exec(line);
        if (m) {
          setEnv(env, "loader", loader, src);
          if (mc) setEnv(env, "minecraft", m[mc], src);
          if (lv) setEnv(env, "loaderVersion", m[lv], src);
          break;
        }
      }
    }
    if (line.includes("--fml.") || line.includes("--launchTarget")) {
      const neo = /--fml\.neoForgeVersion,\s*([\w.\-]+)/.exec(line);
      const target = /--launchTarget,\s*(\w+)/.exec(line);
      if (neo) { setEnv(env, "loader", "neoforge", src); setEnv(env, "loaderVersion", neo[1], src); }
      else if (target && target[1].startsWith("neoforge")) setEnv(env, "loader", "neoforge", src);
      else {
        const forge = /--fml\.forgeVersion,\s*([\w.\-]+)/.exec(line);
        if (forge) { setEnv(env, "loader", "forge", src); setEnv(env, "loaderVersion", forge[1], src); }
        else if (target && (target[1].includes("forge") || target[1].startsWith("fml"))) setEnv(env, "loader", "forge", src);
      }
      const mc = /--fml\.mcVersion,\s*([\w.\-]+)/.exec(line);
      if (mc) setEnv(env, "minecraft", mc[1], src);
    }
    if (line.includes("Java is ")) {
      const m = /Java is (.+?), version ([\w.\-+]+), running on ([^,]+)/.exec(line);
      if (m) { setEnv(env, "java", m[2], src); setEnv(env, "os", m[3].trim(), src); }
    }
    if (line.includes("java version")) {
      const m = /java version ([\w.\-+]+) by ([^;\r\n]+?)(?:; OS (.+?) arch (\S+) version (\S+))?\s*$/.exec(line);
      if (m) {
        setEnv(env, "java", m[1], src);
        setEnv(env, "javaVendor", m[2].trim(), src);
        if (m[3]) setEnv(env, "os", `${m[3]} ${m[5]} (${m[4]})`, src);
      }
    }
    if (line.includes("-Xmx")) setEnv(env, "memoryMb", memoryFlag(line), src);
  }

  function envFromCrashLine(env, line, src) {
    const m = /^\s*([A-Za-z][A-Za-z0-9 #()\/.\-]{1,60}):\s*(.*)$/.exec(line);
    if (!m) return;
    const key = m[1].trim(), value = m[2].trim();
    if (!value) return;
    if (key === "Minecraft Version") setEnv(env, "minecraft", value, src);
    else if (key === "Java Version") {
      const [v, ...vendor] = value.split(",");
      setEnv(env, "java", v.trim(), src);
      setEnv(env, "javaVendor", vendor.join(",").trim() || null, src);
    } else if (key === "Operating System") setEnv(env, "os", value, src);
    else if (key === "JVM Flags") setEnv(env, "memoryMb", memoryFlag(value), src);
    else if (key === "Graphics card #0 name" || key === "GPU") setEnv(env, "gpu", value, src);
    else if (key === "Backend API") {
      const i = value.indexOf(" GL version ");
      if (i > 0) { setEnv(env, "gpu", value.slice(0, i).trim(), src); setEnv(env, "opengl", value.slice(i + 12).split(",")[0].trim(), src); }
    } else if (key === "GL info") {
      const r = /Renderer: '([^']+)'/.exec(value), v = /Version: '([^']+)'/.exec(value);
      if (r) setEnv(env, "gpu", r[1], src);
      if (v) setEnv(env, "opengl", v[1], src);
    } else if (key === "FML") {
      const f = /Powered by Forge ([\w.\-]+)/.exec(value);
      setEnv(env, "loader", "forge", src);
      if (f) setEnv(env, "loaderVersion", f[1], src);
    } else if (key === "Forge") { setEnv(env, "loader", "forge", src); setEnv(env, "loaderVersion", value.split(":").pop().trim(), src); }
    else if (key === "NeoForge" || key === "NeoForge Version") { setEnv(env, "loader", "neoforge", src); setEnv(env, "loaderVersion", value.split(":").pop().trim(), src); }
    else envFromLine(env, line, src);
  }

  const newEnv = () => ({ loader: "unknown", sources: {} });
  const newDoc = (path, kind) => ({ path, kind, entries: [], env: newEnv(), mods: [], desc: null, exception: [], suspected: null, players: new Set(), counts: {}, total: 0, truncated: false, notes: [] });

  // ------------------------------------------------------------------ latest.log
  function parseHeader(line) {
    let m = HEADER.exec(line);
    if (m) return { level: m[3] === "WARNING" ? "WARN" : m[3], ts: m[1], thread: m[2], logger: m[4] || m[5] || null, msg: m[6], extra: [], cut: 0 };
    m = SHORT.exec(line);
    if (m) return { level: m[2] === "WARNING" ? "WARN" : m[2], ts: m[1], thread: null, logger: null, msg: m[3], extra: [], cut: 0 };
    return null;
  }

  function finishFabricList(doc, e, src) {
    const c = /Loading (\d+) mods:/.exec(e.msg);
    if (e.level !== "INFO" || !c) return;
    if (doc.env.modCount == null) { doc.env.modCount = +c[1]; doc.env.sources.modCount = src; }
    for (const l of e.extra) {
      const m = /^\t- ([a-z0-9_\-.]+) (\S+)\s*$/.exec(l);
      if (m) doc.mods.push({ id: m[1], version: m[2], source: src + " (Fabric)" });
    }
    const java = doc.mods.find((m) => m.id === "java");
    if (java) setEnv(doc.env, "java", java.version, src);
  }

  function parseLog(lines, src, kind) {
    const doc = newDoc(src, kind);
    const counts = { TRACE: 0, DEBUG: 0, INFO: 0, WARN: 0, ERROR: 0, FATAL: 0, OTHER: 0 };
    let info = 0, prob = 0, cur = null, n = 0;
    for (const raw of lines) {
      n++;
      const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
      const e = parseHeader(line);
      if (e) {
        if (cur) finishFabricList(doc, cur, src);
        e.line = n;
        counts[e.level]++;
        if (e.msg.includes("Setting user") || e.msg.includes("--username")) players(e.msg, doc.players);
        envFromLine(doc.env, e.msg, src);
        if (PROBLEM.has(e.level)) { if (prob < LIMITS.problems) { doc.entries.push(e); prob++; } }
        else if (e.level === "INFO" && info < LIMITS.info) { doc.entries.push(e); info++; }
        cur = e;
        continue;
      }
      if (!cur) { cur = { line: n, level: null, msg: line, extra: [], cut: 0 }; counts.OTHER++; doc.entries.push(cur); continue; }
      if (cur.extra.length < LIMITS.extra) {
        cur.extra.push(line);
        if (line.includes("-Xmx") || line.includes("--fml.") || line.includes("Java is ")) envFromLine(doc.env, line, src);
      } else cur.cut++;
    }
    if (cur) finishFabricList(doc, cur, src);
    doc.total = n;
    for (const [k, v] of Object.entries(counts)) if (v) doc.counts[k] = v;
    return doc;
  }

  // ------------------------------------------------------------------ crash report
  function pipeTable(lines, start, src) {
    const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
    const head = cells(lines[start]).map((h) => h.toLowerCase());
    const id = head.indexOf("id"), ver = head.indexOf("version");
    if (id < 0 || ver < 0) return [];
    const name = head.indexOf("mod"), state = head.indexOf("state");
    const file = ["source", "file(s)", "file"].map((c) => head.indexOf(c)).find((i) => i >= 0);
    const out = [];
    for (const l of lines.slice(start + 1)) {
      if (!l.trim().startsWith("|")) break;
      const c = cells(l);
      if (c.length <= Math.max(id, ver) || /^[:\-]*$/.test(c[id])) continue;
      out.push({ id: c[id], version: c[ver] || null, name: name >= 0 ? c[name] : null, file: file != null && file >= 0 ? c[file] : null, state: state >= 0 ? c[state] : null, source: src });
    }
    return out;
  }

  function parseCrash(lines, src) {
    const all = lines.slice(0, LIMITS.crashLines).map((l) => (l.endsWith("\r") ? l.slice(0, -1) : l));
    const doc = newDoc(src, "crash_report");
    doc.total = all.length;
    doc.truncated = lines.length > LIMITS.crashLines;
    const env = doc.env, msrc = src + " (lista de mods)";
    let descAt = null, fabric = false, brand = null;
    all.forEach((line, i) => {
      if (descAt === null) {
        const d = /^Description:\s*(.*)$/.exec(line);
        if (d) { doc.desc = d[1].trim(); descAt = i; return; }
      }
      if (doc.suspected === null) {
        const s = /^\s*Suspected Mods?:\s*(.*)$/.exec(line);
        if (s) {
          const block = [s[1].trim()];
          for (const f of all.slice(i + 1, i + 30)) {
            if (!f.startsWith("\t") || /^\s*(Stacktrace:|at )/.test(f)) break;
            block.push(f.trim());
          }
          doc.suspected = block.filter(Boolean).join("\n");
        }
      }
      const b = /brand changed to '([\w\-]+)'/.exec(line);
      if (b) brand = b[1].toLowerCase();
      if (line.includes("Setting user") || line.includes("--username")) players(line, doc.players);
      const st = line.trim();
      if (st.startsWith("Fabric Mods:") || st.startsWith("Quilt Mods:")) {
        fabric = st.startsWith("Fabric");
        if (fabric && env.loader === "unknown") env.loader = "fabric";
        if (!fabric) env.loader = "quilt";
        return;
      }
      if (fabric) {
        if (line.startsWith("\t\t") && !line.startsWith("\t\t\t")) {
          const r = /^\t\t([A-Za-z0-9_\-.]+): (.+)$/.exec(line);
          if (r) {
            const rest = r[2].trim(), sp = rest.lastIndexOf(" ");
            doc.mods.push({ id: r[1], version: sp > 0 ? rest.slice(sp + 1) : rest, name: sp > 0 ? rest.slice(0, sp) : null, source: msrc });
          }
          return;
        }
        if (line.startsWith("\t\t\t")) return;
        fabric = false;
      }
      const row = /^\t\t([^|\t][^|]*?)\s*\|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|/.exec(line);
      if (row && row[3].trim() && row[1].trim().toLowerCase().endsWith(".jar")) {
        doc.mods.push({ id: row[3].trim(), version: row[4].trim() || null, name: row[2].trim() || null, file: row[1].trim(), source: msrc });
        return;
      }
      if (st.startsWith("|") && st.includes("ID") && st.includes("Version")) { doc.mods.push(...pipeTable(all, i, msrc)); return; }
      if (line.startsWith("\t") && line.includes(":")) envFromCrashLine(env, line, src);
    });
    if (descAt !== null) {
      const block = [];
      let started = false, start = null;
      for (let j = descAt + 1; j < all.length; j++) {
        const l = all[j];
        if (!l.trim()) { if (started) break; continue; }
        if (l.startsWith("A detailed walkthrough")) break;
        if (!started) start = j;
        started = true;
        block.push(l);
      }
      doc.exception = block;
      if (block.length) doc.entries.push({ line: start + 1, level: "FATAL", msg: block[0], extra: block.slice(1), cut: 0 });
    }
    if (env.loader === "unknown" && brand && ["fabric", "quilt", "forge", "neoforge"].includes(brand)) { env.loader = brand; env.sources.loader = src; }
    if (env.loader === "forge" && doc.mods.some((m) => m.id === "neoforge")) env.loader = "neoforge";
    if (env.loader === "unknown" && all.slice(-400).some((l) => l.includes("Is Modded: Probably not"))) env.loader = "vanilla";
    const java = doc.mods.find((m) => m.id === "java" && m.version);
    if (java) setEnv(env, "java", java.version, src);
    if (doc.mods.length && env.modCount == null) { env.modCount = doc.mods.length; env.sources.modCount = src; }
    doc.counts = doc.exception.length ? { FATAL: 1 } : {};
    return doc;
  }

  // ------------------------------------------------------------------ JVM hs_err
  function parseJvm(lines, src) {
    const doc = newDoc(src, "jvm_crash");
    const kept = [];
    lines.forEach((raw) => {
      const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
      if (kept.length < LIMITS.jvmLines) kept.push(line);
      if (line.includes("JRE version:")) {
        const m = /JRE version:.*?\(([\d._+\-a-z]+)\)/.exec(line);
        if (m) setEnv(doc.env, "java", m[1], src);
      }
      if (/^(jvm_args:|java_command:|Command Line:)/.test(line)) { setEnv(doc.env, "memoryMb", memoryFlag(line), src); players(line, doc.players); }
    });
    doc.total = lines.length;
    const head = kept.find((l) => l.startsWith("#  ") && l.replace(/[#\s]/g, "")) || "JVM fatal error";
    doc.entries.push({ line: 1, level: "FATAL", msg: head.replace(/^[#\s]+/, ""), extra: kept, cut: 0 });
    doc.counts = { FATAL: 1 };
    return doc;
  }

  function parseText(name, text) {
    const head = text.slice(0, 16384);
    if (head.slice(0, 8192).includes("\u0000")) return null;
    const kind = detectKind(name, head);
    const lines = text.split("\n");
    if (kind === "crash_report") return parseCrash(lines, name);
    if (kind === "jvm_crash") return parseJvm(lines, name);
    const doc = parseLog(lines, name, kind);
    if (kind === "unknown") doc.notes.push("Formato não reconhecido; linhas lidas como texto.");
    return doc;
  }

  // ------------------------------------------------------------------ stack traces
  const FRAME = /^\s*at\s+([^\s(]+)\(([^)]*)\)(?:\s*~?\[([^\]]*)\])?(?:\s*\{([^}]*)\})?/;
  const EXC = /^\s*(?:Exception in thread "[^"]*"\s+)?(Caused by:\s+|Suppressed:\s+)?((?:[a-zA-Z_$][\w$]*\.)+[A-Z][\w$]*(?:Exception|Error|Throwable|Failure))(?::\s?(.*))?$/;
  const PLATFORM_PKG = ["java.", "javax.", "jdk.", "sun.", "com.sun.", "net.minecraft.", "com.mojang.", "net.minecraftforge.", "net.neoforged.", "net.fabricmc.", "org.quiltmc.", "cpw.mods.", "org.spongepowered.", "com.google.", "org.apache.", "io.netty.", "it.unimi.", "org.lwjgl.", "oshi.", "kotlin.", "kotlinx.", "scala.", "org.objectweb.", "com.llamalad7.mixinextras.", "org.slf4j.", "joptsimple.", "LaunchWrapper", "MC-BOOTSTRAP"];
  const PLATFORM_JAR = /^(?:(?:client|server|minecraft)-\d|forge-\d|neoforge-\d|fmlcore-|fmlloader-|fmlearlydisplay-|javafmllanguage-|lowcodelanguage-|mclanguage-|loader-\d|fabric-loader-|quilt-loader-|sponge-mixin-|mixin-\d|modlauncher-|securejarhandler-|bootstraplauncher-|eventbus-|coremods-|datafixerupper-|brigadier-|authlib-|lwjgl|guava-|netty-|gson-|log4j-|fastutil-|jopt-simple-|asm-|intermediary)/i;
  const LIBRARY_MODS = new Set(["fabric-api", "fabric_api", "quilted_fabric_api", "qsl", "architectury", "kotlinforforge", "fabric-language-kotlin", "forge", "neoforge", "minecraft", "fml", "fabricloader", "java"]);

  const isPlatformClass = (c) => !c.includes(".") || PLATFORM_PKG.some((p) => c.startsWith(p));
  function cleanJar(j) {
    j = j.trim();
    for (const s of ["%23", "#", "!/", ":"]) { const i = j.indexOf(s); if (i > 0) j = j.slice(0, i); }
    return j.trim();
  }
  function isPlatformJar(j) {
    const n = cleanJar(j).toLowerCase();
    return !n.endsWith(".jar") || PLATFORM_JAR.test(n);
  }

  function parseFrame(line) {
    const m = FRAME.exec(line);
    if (!m) return null;
    let target = m[1], module = null;
    if (target.includes("/")) {
      const parts = target.split("/");
      target = parts.pop();
      for (const p of parts) { const mm = /^([a-z][a-z0-9_\-]{1,63})@([^/]+)$/.exec(p); if (mm) module = mm[1]; }
    }
    const dot = target.lastIndexOf(".");
    const cls = dot > 0 ? target.slice(0, dot) : target;
    const f = { raw: line.trim(), cls, method: target.slice(dot + 1), jar: m[3] ? cleanJar(m[3]) : null, module, mixins: [...(m[4] || "").matchAll(/pl:mixin:APP:([\w.\-]+\.json)/g)].map((x) => x[1]) };
    f.platform = (() => {
      if (f.module && !LIBRARY_MODS.has(f.module) && f.module !== "minecraft") return false;
      if (f.jar && !isPlatformJar(f.jar)) return false;
      return isPlatformClass(f.cls);
    })();
    return f;
  }

  function parseExceptions(lines) {
    const out = [];
    let cur = null;
    lines.forEach((line, i) => {
      const f = parseFrame(line);
      if (f) { if (cur) cur.frames.push(f); return; }
      const m = EXC.exec(line);
      if (m) { cur = { type: m[2], msg: (m[3] || "").trim(), idx: i, cause: !!m[1], frames: [] }; out.push(cur); }
    });
    return out;
  }
  const simple = (t) => t.split(".").pop();
  const header = (e) => (e.msg ? `${e.type}: ${e.msg}` : e.type);

  function findSuspects(frames, jarToMod, mixinToMod) {
    const counts = new Map();
    const add = (kind, key, mod) => {
      const k = kind + "\u0000" + key;
      const v = counts.get(k) || { kind, key, count: 0, mod };
      v.count++;
      counts.set(k, v);
    };
    for (const f of frames) {
      if (f.module && f.module !== "minecraft") add("mod", f.module, f.module);
      else if (f.jar && !isPlatformJar(f.jar)) add("jar", f.jar, jarToMod[f.jar.toLowerCase()] || null);
      else if (!isPlatformClass(f.cls)) add("package", f.cls.split(".").slice(0, 3).join("."), null);
      for (const c of f.mixins) add("mixin", c, mixinToMod[c] || null);
    }
    return [...counts.values()].sort((a, b) => b.count - a.count || a.kind.localeCompare(b.kind) || a.key.localeCompare(b.key));
  }
  const strong = (s) => s.filter((x) => x.kind !== "package" && !LIBRARY_MODS.has(x.mod || x.key));

  function guessMixinOwner(cfg) {
    const name = cfg.replace(/\.json$/, "");
    for (const mk of [".mixins", "-mixins", "_mixins", ".mixin", "-mixin", "_mixin"]) if (name.includes(mk)) return name.split(mk)[0] || null;
    if (name.startsWith("mixins.")) return name.slice(7).split(".")[0] || null;
    return null;
  }

  // ------------------------------------------------------------------ privacy
  function redactor(enabled, names) {
    const list = [...names].filter((n) => n.length >= 3).sort((a, b) => b.length - a.length);
    const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const playerRe = list.length ? new RegExp("(?<![A-Za-z0-9_])(" + list.map(esc).join("|") + ")(?![A-Za-z0-9_])", "g") : null;
    return (t) => {
      if (!enabled || !t) return t;
      t = t.replace(/\b([A-Z]:[\\/]+(?:Users|Documents and Settings)[\\/]+)([^\\/:*?"<>|\r\n]+)/gi, "$1<user>");
      t = t.replace(/(\/home\/|\/Users\/|\/var\/home\/)([^/\s:"']+)/g, "$1<user>");
      t = t.replace(/(--(?:accessToken|uuid|xuid|clientId|session)[,=\s]+)([^\s,\]]+)/gi, "$1<redacted>");
      t = t.replace(/(token:)([A-Za-z0-9._\-]{8,})(:[0-9a-f]{32})?/gi, "$1<redacted>");
      t = t.replace(/^(\s*(?:USERNAME|USER|LOGNAME|USERDOMAIN|COMPUTERNAME|HOSTNAME)\s*=\s*)(\S.*)$/gim, "$1<user>");
      t = t.replace(/(user\.name\s*[=:]\s*)(\S+)/gi, "$1<user>");
      t = t.replace(/\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b/g, "<email>");
      t = t.replace(/\b(?:\d{1,3}\.){3}\d{1,3}:\d{2,5}\b/g, "<server-address>");
      t = t.replace(/(Connecting to )([^\s,]+)(, ?\d+)?/g, "$1<server-address>");
      if (playerRe) t = t.replace(playerRe, "<player>");
      return t;
    };
  }

  Object.assign(MCA, {
    LIMITS, detectKind, javaMajor, classFileToJava, requiredJava, memoryFlag, parseText, parseLog, parseCrash, parseJvm,
    parseFrame, parseExceptions, findSuspects, strong, simple, header, isPlatformClass, isPlatformJar, guessMixinOwner,
    redactor, LIBRARY_MODS,
  });
})(typeof window !== "undefined" ? window : globalThis);
