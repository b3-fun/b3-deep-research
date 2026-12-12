import {build} from "esbuild"
import {execFileSync} from "node:child_process"
import {existsSync, mkdirSync} from "node:fs"

const out = existsSync("../public") ? "../public" : "../static"
mkdirSync(out, { recursive: true })
await build({
  entryPoints: ["src/main.tsx"], bundle: true, minify: true, format: "iife",
  target: "es2022", supported: { "template-literal": false }, jsx: "automatic", define: { "process.env.NODE_ENV": '"production"' },
  outfile: out + "/b3iq-controls.js", legalComments: "eof",
})
execFileSync(process.execPath, ["node_modules/@tailwindcss/cli/dist/index.mjs",
  "-i", "src/styles.css", "-o", out + "/b3iq-controls.css", "--minify"], {stdio: "inherit"})
