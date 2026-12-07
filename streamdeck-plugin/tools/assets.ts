import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { tmpdir } from "node:os";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { deflateSync } from "node:zlib";

function crc32(bytes: Buffer): number {
  let crc = 0xffffffff;
  for (const byte of bytes) {
    crc ^= byte;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function chunk(type: string, data: Buffer): Buffer {
  const name = Buffer.from(type);
  const size = Buffer.alloc(4);
  size.writeUInt32BE(data.length);
  const checksum = Buffer.alloc(4);
  checksum.writeUInt32BE(crc32(Buffer.concat([name, data])));
  return Buffer.concat([size, name, data, checksum]);
}

function png(size: number, transparent: boolean, background = [28, 68, 52], traces = true): Buffer {
  const rows = Buffer.alloc((size * 4 + 1) * size);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const u = x / size, v = y / size;
      const line = traces && ((Math.abs(v - 0.3) < 0.035 && u > 0.2 && u < 0.65) ||
        (Math.abs(u - 0.65) < 0.035 && v > 0.3 && v < 0.7) ||
        (Math.abs(v - 0.7) < 0.035 && u > 0.35 && u < 0.8) ||
        Math.hypot(u - 0.2, v - 0.3) < 0.08 ||
        Math.hypot(u - 0.8, v - 0.7) < 0.08);
      const offset = y * (size * 4 + 1) + 1 + x * 4;
      rows[offset] = line ? 255 : background[0]!;
      rows[offset + 1] = line ? 255 : background[1]!;
      rows[offset + 2] = line ? 255 : background[2]!;
      rows[offset + 3] = transparent && !line ? 0 : 255;
    }
  }
  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0);
  header.writeUInt32BE(size, 4);
  header[8] = 8;
  header[9] = 6;
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk("IHDR", header), chunk("IDAT", deflateSync(rows)), chunk("IEND", Buffer.alloc(0)),
  ]);
}

const directory = "com.matt448.fusion-deck.sdPlugin/imgs";
mkdirSync(directory, { recursive: true });
copyFileSync("../LICENSE", "com.matt448.fusion-deck.sdPlugin/LICENSE");
const require = createRequire(import.meta.url);
const visited = new Set<string>();
const licenses: string[] = [];
function includeLicense(name: string, from: string): void {
  let directory = dirname(require.resolve(name, { paths: [from] }));
  while (true) {
    const manifestPath = join(directory, "package.json");
    if (existsSync(manifestPath)) {
      const manifest = JSON.parse(readFileSync(manifestPath, "utf8"));
      if (manifest.name === name) {
        if (visited.has(directory)) return;
        visited.add(directory);
        const files = readdirSync(directory).filter((file) => /^licen[cs]e(?:\..+)?$/i.test(file));
        if (files.length === 0) throw new Error(`Missing license notice for ${name}`);
        licenses.push(`${name} ${manifest.version}\n${files.map((file) => readFileSync(join(directory, file), "utf8")).join("\n")}`);
        for (const dependency of Object.keys(manifest.dependencies ?? {})) includeLicense(dependency, directory);
        return;
      }
    }
    const parent = dirname(directory);
    if (parent === directory) throw new Error(`Cannot find package manifest for ${name}`);
    directory = parent;
  }
}
const dependencies = JSON.parse(readFileSync("package.json", "utf8")).dependencies;
for (const name of Object.keys(dependencies)) includeLicense(name, process.cwd());
writeFileSync("com.matt448.fusion-deck.sdPlugin/THIRD_PARTY_LICENSES.txt", licenses.join("\n\n---\n\n"));
for (const [name, size, transparent] of [
  ["plugin", 256, false], ["plugin@2x", 512, false],
  ["category", 28, true], ["category@2x", 56, true],
  ["action", 20, true], ["action@2x", 40, true],
  ["key", 72, false], ["key@2x", 144, false],
] as const) {
  writeFileSync(`${directory}/${name}.png`, png(size, transparent));
}
for (const [name, size] of [["auto-key", 72], ["auto-key@2x", 144]] as const) {
  writeFileSync(`${directory}/${name}.png`, png(size, false, [255, 111, 0], false));
}

const bundle = "com.matt448.fusion-deck.sdPlugin";
mkdirSync(join(bundle, "bin"), { recursive: true });
const windows = process.env.WINDIR;
if (!windows) throw new Error("Building the Windows focus helper requires WINDIR");
const compiled = spawnSync(join(windows, "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe"), [
  "/nologo", "/target:exe", "/platform:anycpu", "/optimize+",
  `/out:${join(bundle, "bin", "foreground.exe")}`, "native\\Foreground.cs",
], { encoding: "utf8" });
if (compiled.error || compiled.status !== 0) throw new Error(`Focus helper build failed: ${compiled.error?.message ?? compiled.stdout + compiled.stderr}`);

function uuid(name: string): string {
  const bytes = createHash("sha256").update(`fusion-deck:${name}`).digest().subarray(0, 16);
  bytes[6] = (bytes[6]! & 15) | 64;
  bytes[8] = (bytes[8]! & 63) | 128;
  const hex = bytes.toString("hex");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function profileAction(action: string, name: string, role: string) {
  return {
    ActionID: uuid(`${role}:${action}`), LinkedTitle: true, Name: name,
    Plugin: { Name: "Fusion Deck", UUID: "com.matt448.fusion-deck", Version: "0.10.5.0" },
    Resources: null, Settings: action === "profiles" ? { role } : {}, State: 0,
    States: [{ FontSize: 11, ShowTitle: true, TitleAlignment: action === "profiles" ? "middle" : "bottom", TitleColor: "#FFFFFF" }],
    UUID: `com.matt448.fusion-deck.${action}`,
  };
}

mkdirSync(join(bundle, "profiles"), { recursive: true });
for (const [role, name, file] of [
  ["generic", "Fusion", "Fusion"],
  ["pcb", "Fusion - PCB", "Fusion-PCB"],
  ["schematic", "Fusion - Schematic", "Fusion-Schematic"],
  ["mechanical", "Fusion - Design", "Fusion-Mechanical"],
] as const) {
  const scratch = mkdtempSync(join(tmpdir(), "fusion-deck-profile-"));
  try {
    const root = join(scratch, `${uuid(role).toUpperCase()}.sdProfile`);
    const page = uuid(`${role}:page`);
    const pages = join(root, "Profiles", page.toUpperCase());
    mkdirSync(pages, { recursive: true });
    writeFileSync(join(root, "manifest.json"), JSON.stringify({
      Device: { Model: "20GBA9901", UUID: "" }, Name: name,
      Pages: { Current: page, Default: page, Pages: [page] }, Version: "3.0",
    }));
    const actions: Record<string, ReturnType<typeof profileAction>> = {
      "4,0": profileAction("profiles", "Automatic Profiles", role),
    };
    if (role === "pcb") actions["0,0"] = profileAction("ratsnest", "RATSNEST", role);
    writeFileSync(join(pages, "manifest.json"), JSON.stringify({
      Controllers: [{ Actions: actions, Type: "Keypad" }], Icon: "", Name: "",
    }));
    const archive = join(scratch, `${file}.streamDeckProfile`);
    const quote = (path: string) => `'${path.replaceAll("'", "''")}'`;
    const zipped = spawnSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command",
      `Add-Type -AssemblyName System.IO.Compression.FileSystem; [System.IO.Compression.ZipFile]::CreateFromDirectory(${quote(root)}, ${quote(archive)}, [System.IO.Compression.CompressionLevel]::Optimal, $true)`,
    ], { encoding: "utf8", windowsHide: true });
    if (zipped.error || zipped.status !== 0) throw new Error(`Profile packaging failed: ${zipped.error?.message ?? zipped.stderr}`);
    copyFileSync(archive, join(bundle, "profiles", `${file}.streamDeckProfile`));
  } finally {
    rmSync(scratch, { recursive: true });
  }
}
