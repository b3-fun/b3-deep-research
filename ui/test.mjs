import { test } from "node:test"
import assert from "node:assert/strict"
import { existsSync, readFileSync, readdirSync } from "node:fs"

const folder = existsSync("../public") ? "../public" : "../static"
const source = file => readFileSync(folder + "/" + file, "utf8")
const files = readdirSync(folder).filter(name => /\.(html|js)$/.test(name) && name !== "b3iq-controls.js")

test("template markup and runtime use the shared controls", () => {
  for (const file of files) {
    const text = source(file)
    const raw = /<(input|textarea|select)\b|(?:createElement|\bel)\(\s*["'`](input|textarea|select)["'`]|(?<![\w$.])(?:window\.)?(alert|confirm|prompt)\s*\(/i
    assert.equal(text.match(raw)?.[0], undefined, file)
  }
})
test("controls load before every interactive app entry point", () => {
  const pages = files.filter(name => name.endsWith(".html") && /b3iq-activity\.js/.test(source(name)))
  assert.ok(pages.length)
  for (const page of pages) {
    const html = source(page)
    assert.match(html, /b3iq-controls\.css/)
    assert.match(html, /b3iq-controls\.js[\s\S]+b3iq-activity\.js[\s\S]+(?:app|forge)\.js/)
  }
  for (const ext of ["css","js"]) assert.ok(source("b3iq-controls." + ext).length)
})
