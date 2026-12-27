import { build } from "esbuild";
import { copyFile, mkdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

process.chdir(fileURLToPath(new URL(".", import.meta.url)));
const out = "../.upstream/pages";
await mkdir(out + "/crlm-1072", { recursive: true });
for (const name of ["ct.bin", "layers.bin", "surfaces.bin", "info.json"]) {
  await copyFile("public/crlm-1072/" + name, out + "/crlm-1072/" + name);
}
await build({
  stdin: {
    contents: `
      import { createRoot } from "react-dom/client";
      import "@fontsource/inter/latin-400.css";
      import "@fontsource/inter/latin-500.css";
      import "@fontsource/inter/latin-600.css";
      import "@fontsource/inter/latin-700.css";
      import "./app/style.css";
      import Trial from "./app/trial/page.jsx";
      createRoot(document.getElementById("root")).render(<Trial />);
    `,
    resolveDir: process.cwd(),
    loader: "jsx",
  },
  define: {
    "process.env.NEXT_PUBLIC_DEMO_ONLY": '"1"',
    "process.env.NODE_ENV": '"production"',
  },
  absWorkingDir: process.cwd(),
  conditions: ["style"],
  bundle: true,
  minify: true,
  legalComments: "inline",
  jsx: "automatic",
  loader: { ".woff2": "file", ".woff": "file" },
  outfile: out + "/viewer.js",
});
await copyFile("node_modules/@fontsource/inter/LICENSE", out + "/Inter-LICENSE.txt");
await copyFile("node_modules/three/LICENSE", out + "/Three-LICENSE.txt");
await writeFile(out + "/.nojekyll", "");
await writeFile(out + "/index.html", `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Upstream | Interactive liver CT demo</title>
<link rel="stylesheet" href="./viewer.css">
<script defer src="./viewer.js"></script></head>
<body><div id="root"></div><noscript>Enable JavaScript to explore the CT study.</noscript></body></html>`);
