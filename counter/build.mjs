import { createHash } from "node:crypto";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const here = fileURLToPath(new URL(".", import.meta.url));
const out = here + "dist/";
rmSync(out, { recursive: true, force: true });
mkdirSync(out);
await build({ entryPoints: { app: here + "main.jsx" }, bundle: true, minify: true, jsx: "automatic", target: "es2020",
  legalComments: "eof", define: { "process.env.NODE_ENV": '"production"' }, outdir: out });
for (const [from, to] of [["index.html"], ["style.css", "app.css"], ["icon.svg"], ["manifest.webmanifest"]]) cpSync(here + from, out + (to || from));
cpSync(here + "../web/JSQR-LICENSE.txt", out + "JSQR-LICENSE.txt");
const hash = createHash("sha256");
for (const name of ["index.html", "app.js", "app.css", "icon.svg", "manifest.webmanifest"]) hash.update(readFileSync(out + name));
writeFileSync(out + "sw.js", readFileSync(here + "sw.js", "utf8").replace("__VERSION__", hash.digest("hex").slice(0, 12)));
console.log("Built counter/dist");
