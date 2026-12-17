// Compare the JS engine with the Python engine on the same inputs.
// Usage: python webapp/parity_cases.py && node webapp/parity_test.mjs
// Components are compared case-insensitively; titles/explanations are not compared (JS text is Portuguese).
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const here = dirname(fileURLToPath(import.meta.url));
for (const f of ["engine-core.js", "engine-rules.js", "engine-jar.js"]) vm.runInThisContext(readFileSync(join(here, f), "utf8"), { filename: f });
const MCA = globalThis.MCA;
const cases = JSON.parse(readFileSync(join(here, "dist", "parity.json"), "utf8"));

// Components that are human text in each language (the rest are IDs and must match exactly).
const TEXT = {
  "Java heap memory": "Memória do Java (heap)", "Java Metaspace": "Metaspace do Java", "Java direct memory": "Memória direta do Java",
  "System memory": "Memória do sistema", "NVIDIA graphics driver": "Driver de vídeo NVIDIA", "Graphics driver": "Driver de vídeo",
  "GPU video memory": "Memória da placa de vídeo", "Shaders / rendering mod": "Shaders / mod de renderização", "mod loading": "carregamento de mods",
  "Server tick": "Tick do servidor", "Unknown": "Desconhecido", "Datapacks": "Datapacks", "mods folder": "pasta mods", "World save": "Mundo salvo", "Registries": "Registros",
  "Resource pack / textures": "Resource pack / texturas", "Rendering": "Renderização",
};
const key = (r) => [r[0], (TEXT[r[1]] || r[1]).replace(/^code in /, "código em ").toLowerCase(), r[2], r[3]].join(" | ");

let fail = 0, total = 0;
for (const [name, c] of Object.entries(cases)) {
  total++;
  const res = MCA.analyze(c.files, [], {});
  const got = res.diagnoses.map((d) => [d.rule, d.component, d.severity, d.status]).map(key).sort();
  const want = c.expected.map(key).sort();
  if (JSON.stringify(got) !== JSON.stringify(want)) {
    fail++;
    console.log(`FAIL ${name}\n  python: ${want.join("\n          ")}\n  js:     ${got.join("\n          ")}`);
  }
}

// Jar metadata reader: build a stored+deflated zip in memory and read it back.
async function zip(files) {
  const { deflateRawSync } = await import("node:zlib");
  const enc = new TextEncoder(), parts = [], central = [];
  let off = 0;
  for (const [name, text] of Object.entries(files)) {
    const raw = enc.encode(text), data = deflateRawSync(raw), n = enc.encode(name);
    const lh = Buffer.alloc(30); lh.writeUInt32LE(0x04034b50, 0); lh.writeUInt16LE(8, 8); lh.writeUInt32LE(data.length, 18); lh.writeUInt32LE(raw.length, 22); lh.writeUInt16LE(n.length, 26);
    const ch = Buffer.alloc(46); ch.writeUInt32LE(0x02014b50, 0); ch.writeUInt16LE(8, 10); ch.writeUInt32LE(data.length, 20); ch.writeUInt32LE(raw.length, 24); ch.writeUInt16LE(n.length, 28); ch.writeUInt32LE(off, 42);
    parts.push(lh, n, data); central.push(ch, n);
    off += 30 + n.length + data.length;
  }
  const cd = Buffer.concat(central), end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt32LE(cd.length, 12); end.writeUInt32LE(off, 16);
  return new Blob([Buffer.concat([...parts, cd, end])]);
}
const jars = [
  [{ "fabric.mod.json": JSON.stringify({ id: "examplemod", version: "1.4.0", mixins: ["examplemod.mixins.json"] }) }, "a.jar", "examplemod", "1.4.0"],
  [{ "META-INF/mods.toml": 'modLoader="javafml"\n[[mods]]\nmodId="fictionlib"\nversion="${file.jarVersion}"\n[[dependencies.fictionlib]]\nmodId="forge"', "META-INF/MANIFEST.MF": "Implementation-Version: 2.1.0\nMixinConfigs: fictionlib.mixins.json\n" }, "b.jar", "fictionlib", "2.1.0"],
  [{ "mcmod.info": JSON.stringify([{ modid: "oldmod", version: "1.0" }]) }, "c.jar", "oldmod", "1.0"],
];
const readMods = [];
for (const [files, name, id, ver] of jars) {
  total++;
  const mods = await MCA.readJar(await zip(files), name);
  readMods.push(...mods);
  if (!mods.length || mods[0].id !== id || mods[0].version !== ver) { fail++; console.log(`FAIL jar ${name}: ${JSON.stringify(mods)}`); }
}
total++;
const dupMods = [...readMods, { ...readMods[0], file: "a-copy.jar" }];
const dup = MCA.analyze([{ name: "latest.log", text: "[10:00:00] [main/INFO]: ok\n" }], dupMods, {}).diagnoses;
if (!dup.some((d) => d.rule === "mods.duplicate" && d.component === "examplemod")) { fail++; console.log("FAIL jar duplicate detection"); }

console.log(`${total - fail}/${total} parity checks passed`);
process.exit(fail ? 1 : 0);
