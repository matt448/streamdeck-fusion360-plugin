import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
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

function png(size: number, transparent: boolean): Buffer {
  const rows = Buffer.alloc((size * 4 + 1) * size);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const u = x / size, v = y / size;
      const line = (Math.abs(v - 0.3) < 0.035 && u > 0.2 && u < 0.65) ||
        (Math.abs(u - 0.65) < 0.035 && v > 0.3 && v < 0.7) ||
        (Math.abs(v - 0.7) < 0.035 && u > 0.35 && u < 0.8) ||
        Math.hypot(u - 0.2, v - 0.3) < 0.08 ||
        Math.hypot(u - 0.8, v - 0.7) < 0.08;
      const offset = y * (size * 4 + 1) + 1 + x * 4;
      rows[offset] = line ? 255 : 28;
      rows[offset + 1] = line ? 255 : 68;
      rows[offset + 2] = line ? 255 : 52;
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
