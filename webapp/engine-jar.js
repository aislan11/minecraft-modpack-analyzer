/* MCA web engine, part 3: read mod metadata from .jar files without extracting or running them.
 * Reads the ZIP central directory, then decompresses only small metadata entries
 * (fabric.mod.json, quilt.mod.json, mods.toml, neoforge.mods.toml, mcmod.info, MANIFEST.MF). */
(function (root) {
  "use strict";
  const M = root.MCA;
  const WANT = ["fabric.mod.json", "quilt.mod.json", "META-INF/mods.toml", "META-INF/neoforge.mods.toml", "mcmod.info", "META-INF/MANIFEST.MF"];
  const MAX_ENTRY = 1000000;

  async function bytes(blob, start, end) { return new Uint8Array(await blob.slice(start, end).arrayBuffer()); }
  async function inflate(data) {
    const stream = new Blob([data]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
    const buf = new Uint8Array(await new Response(stream).arrayBuffer());
    return buf.length > MAX_ENTRY ? null : buf;
  }

  async function entries(blob) {
    const size = blob.size, tailStart = Math.max(0, size - 65557), tail = await bytes(blob, tailStart, size);
    const dv = new DataView(tail.buffer);
    let eocd = -1;
    for (let i = tail.length - 22; i >= 0; i--) if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
    if (eocd < 0) throw new Error("not a zip");
    const cdSize = dv.getUint32(eocd + 12, true), cdOff = dv.getUint32(eocd + 16, true);
    if (cdOff === 0xffffffff || cdOff + cdSize > size) throw new Error("zip64 or corrupt");
    const cd = await bytes(blob, cdOff, cdOff + cdSize), c = new DataView(cd.buffer), dec = new TextDecoder();
    const found = {};
    for (let p = 0; p + 46 <= cd.length && c.getUint32(p, true) === 0x02014b50;) {
      const flags = c.getUint16(p + 8, true), method = c.getUint16(p + 10, true), comp = c.getUint32(p + 20, true), raw = c.getUint32(p + 24, true);
      const nl = c.getUint16(p + 28, true), xl = c.getUint16(p + 30, true), cl = c.getUint16(p + 32, true), local = c.getUint32(p + 42, true);
      const name = dec.decode(cd.subarray(p + 46, p + 46 + nl));
      if (WANT.includes(name) && !(flags & 1) && raw <= MAX_ENTRY && comp <= MAX_ENTRY) found[name] = { method, comp, local };
      p += 46 + nl + xl + cl;
    }
    const out = {};
    for (const [name, e] of Object.entries(found)) {
      const lh = await bytes(blob, e.local, e.local + 30), l = new DataView(lh.buffer);
      if (l.getUint32(0, true) !== 0x04034b50) continue;
      const start = e.local + 30 + l.getUint16(26, true) + l.getUint16(28, true);
      const data = await bytes(blob, start, start + e.comp);
      const plain = e.method === 0 ? data : e.method === 8 ? await inflate(data) : null;
      if (plain) out[name] = dec.decode(plain);
    }
    return out;
  }

  function lenient(text) {
    try { return JSON.parse(text); } catch (e) {
      return JSON.parse(text.replace(/^\s*\/\/.*$/gm, "").replace(/,(\s*[}\]])/g, "$1").replace(/[\u0000-\u001f]+/g, " "));
    }
  }
  const mixinList = (v) => (typeof v === "string" ? [v] : Array.isArray(v) ? v.map((x) => (typeof x === "string" ? x : x && x.config)).filter(Boolean) : []);
  function manifest(text) {
    const out = {}; let last = null;
    for (const line of (text || "").split(/\r?\n/)) {
      if (line.startsWith(" ") && last) { out[last] += line.slice(1); continue; }
      const i = line.indexOf(":"); if (i > 0) { last = line.slice(0, i).trim(); out[last] = line.slice(i + 1).trim(); }
    }
    return out;
  }

  function parseMeta(files, file) {
    const mf = manifest(files["META-INF/MANIFEST.MF"]);
    const extra = (mf.MixinConfigs || "").split(",").map((s) => s.trim()).filter(Boolean);
    let mods = [];
    try {
      if (files["fabric.mod.json"]) {
        const d = lenient(files["fabric.mod.json"]);
        if (d && typeof d.id === "string") mods = [{ id: d.id, version: d.version != null ? String(d.version) : null, name: d.name || null, mixins: mixinList(d.mixins) }];
      } else if (files["quilt.mod.json"]) {
        const d = lenient(files["quilt.mod.json"]), q = d && d.quilt_loader;
        if (q && typeof q.id === "string") mods = [{ id: q.id, version: q.version != null ? String(q.version) : null, name: (q.metadata || {}).name || null, mixins: mixinList(d.mixin) }];
      } else if (files["META-INF/mods.toml"] || files["META-INF/neoforge.mods.toml"]) {
        const t = files["META-INF/neoforge.mods.toml"] || files["META-INF/mods.toml"];
        const mixins = [...t.matchAll(/^\s*config\s*=\s*"([^"]+)"/gm)].map((m) => m[1]);
        for (const block of t.split(/^\s*\[\[mods\]\]\s*$/m).slice(1)) {
          const body = block.split(/^\s*\[/m)[0];
          const id = /^\s*modId\s*=\s*"([^"]+)"/m.exec(body);
          if (!id) continue;
          let ver = (/^\s*version\s*=\s*"([^"]+)"/m.exec(body) || [])[1] || null;
          if (ver && ver.includes("${file.jarVersion}")) ver = mf["Implementation-Version"] || null;
          mods.push({ id: id[1], version: ver, name: (/^\s*displayName\s*=\s*"([^"]+)"/m.exec(body) || [])[1] || null, mixins: [...mixins] });
        }
      } else if (files["mcmod.info"]) {
        const d = lenient(files["mcmod.info"]), list = Array.isArray(d) ? d : (d && d.modList) || [];
        mods = list.filter((x) => x && typeof x.modid === "string").map((x) => ({ id: x.modid, version: x.version ? String(x.version) : null, name: x.name || null, mixins: [] }));
      }
    } catch (e) { mods = []; }
    for (const m of mods) { m.file = file; m.source = "metadados do jar"; for (const c of extra) if (!m.mixins.includes(c)) m.mixins.push(c); }
    return mods;
  }

  async function readJar(blob, name) { return parseMeta(await entries(blob), name); }
  Object.assign(M, { readJar, parseJarMeta: parseMeta });
})(typeof window !== "undefined" ? window : globalThis);
