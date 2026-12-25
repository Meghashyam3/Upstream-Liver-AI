import { build } from "esbuild";
import { mkdir, readFile, writeFile } from "node:fs/promises";
const {
  outputFiles: [js],
} = await build({
  entryPoints: ["trial/main.js"],
  bundle: true,
  minify: true,
  write: false,
  legalComments: "inline",
  format: "iife",
});
const read = (file) => readFile(file, "utf8");
const css = await read("trial/style.css");
const notice = await read("node_modules/three/LICENSE");
const html = (await read("trial/page.html"))
  .replace("/*styles*/", () => css)
  .replace(
    "/*bundle*/",
    () =>
      "/*! " + notice + " */\n" + js.text.replace(/<\/script/gi, "<\\/script"),
  );

await mkdir("out/practice", { recursive: true });
await writeFile("out/practice/index.html", html);
