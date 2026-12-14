import { test } from "node:test"
import assert from "node:assert/strict"
import { existsSync } from "node:fs"
import { chromium } from "playwright-core"

const dir = existsSync("../public") ? "../public/" : "../static/"
test("shadcn fields, keyboard navigation, form data and confirmation", async t => {
  const browser = await chromium.launch({channel: "chrome"})
  t.after(() => browser.close())
  const page = await browser.newPage({viewport: {width: 390, height: 844}})
  page.setDefaultTimeout(3000)
  const errors = []
  page.on("pageerror", e => errors.push(e.message))
  await page.setContent(`<html data-theme="dark"><body>
    <form>
      <label>Title<b3-input name="title" class="px-1 px-4" required></b3-input></label>
      <b3-textarea maxlength="80" name="details">Example</b3-textarea>
      <label><b3-checkbox name="check" value="yes"></b3-checkbox>Check</label>
      <b3-radio-group name="depth" value="quick" aria-label="Depth">
        <b3-radio value="quick">Quick</b3-radio><b3-radio value="deep">Deep</b3-radio>
      </b3-radio-group>
      <b3-select id="run" name="run" aria-label="Run">
        <option value="a">A</option><option value="b">B</option>
      </b3-select>
      <button type="button" id="review">Review</button>
      <button type="button" disabled>Unavailable</button>
    </form></body></html>`)
  for (const file of ["b3iq-ui.css", "b3iq-controls.css"]) await page.addStyleTag({path: dir + file})
  await page.addScriptTag({path:dir + "b3iq-controls.js"})
  await page.evaluate(() => {
    B3UI.mount()
    B3UI.mount()
    window.changes = []
    document.addEventListener("change", event => changes.push(event.target.getAttribute("role")))
    document.querySelector("#review").onclick = () => {
      window.answer = B3UI.confirm({title: "Delete?", description: "Remove this draft.", destructive: true})
    }
  })
  const title = page.getByLabel("Title")
  await title.fill("Test")
  const classes = (await title.getAttribute("class")).split(" ")
  assert.ok(classes.includes("px-4") && !classes.includes("px-1"))
  await page.getByRole("checkbox").click()
  await page.getByRole("radio", {name: "Quick"}).press("ArrowRight", {delay:100})
  await page.waitForFunction(() => document.activeElement?.textContent === "Deep" && document.activeElement.getAttribute("aria-checked") === "true")
  await page.getByRole("combobox").click()
  await page.waitForFunction(() => document.activeElement?.getAttribute("role") === "option")
  await page.keyboard.press("ArrowDown")
  await page.waitForFunction(() => document.activeElement?.textContent === "B")
  await page.keyboard.press("Enter")
  await page.waitForFunction(() => document.querySelector("#run").value === "b")
  assert.deepEqual(await page.evaluate(() => changes.filter(Boolean)), ["checkbox","radiogroup","combobox"])
  const data = () => page.evaluate(() => Object.fromEntries(new FormData(document.forms[0])))
  assert.deepEqual(await data(), {title:"Test", details:"Example", check:"yes", depth:"deep", run:"b"})
  await page.evaluate(() => document.forms[0].reset())
  assert.deepEqual(await data(), {title:"", details:"Example", depth:"quick", run:"a"})
  const review = page.locator("#review")
  const cursor = el => getComputedStyle(el).cursor
  assert.equal(await review.evaluate(cursor), "pointer")
  assert.equal(await page.getByText("Unavailable").evaluate(cursor), "not-allowed")
  await review.click()
  await page.getByRole("alertdialog").waitFor()
  assert.equal(await page.evaluate(() => document.activeElement.textContent), "Cancel")
  await page.keyboard.press("Escape")
  assert.equal(await page.evaluate(() => answer), false)
  assert.equal(await page.evaluate(() => document.activeElement.id), "review")
  await review.click()
  await page.getByRole("button", {name: "Confirm"}).click()
  assert.equal(await page.evaluate(() => answer), true)
  assert.deepEqual(errors, [])
})

test("the run inspector follows live events, opens agent output and clears between runs", async t => {
  const browser = await chromium.launch({channel: "chrome"})
  t.after(() => browser.close())
  const page = await browser.newPage({viewport: {width: 390, height: 844}})
  page.setDefaultTimeout(4500)
  await page.setContent('<!doctype html><html data-theme="dark"><body></body></html>')
  for (const file of ["b3iq-ui.css", "b3iq-controls.css"]) await page.addStyleTag({path: dir + file})
  for (const file of ["b3iq-controls.js", "b3iq-activity.js"]) await page.addScriptTag({path: dir + file})
  await page.evaluate(() => {
    const run = window.run = B3Activity.start({title: "Review"})
    run.log("Render","Page ready")
  })
  await page.locator(".bm-trigger").click()
  await page.locator(".bm-steps button").first().click()
  await page.evaluate(() => {
    run.snapshot({agents: Array.from({length:60}, (_, i) => ({
      key:String(i), status:"running", label:"Layout "+i, detail:"Bearer example",
      inspect: () => {window.inspected = i}
    })), vms:61, costUsd:0.045})
    run.log("Checks","Ready to compare")
  })
  await page.locator(".bm-index button").nth(59).click()
  assert.equal(await page.locator(".bm-focus h3").innerText(),"Layout 59")
  assert.equal(await page.locator(".bm-focus p").innerText(),"[hidden]")
  await page.getByText("Timeline",{exact:true}).click()
  assert.match(await page.locator(".bm-trace").innerText(),/Ready to compare/)
  await page.getByText("Map",{exact:true}).first().click()
  await page.locator(".bm-focus button").click()
  await page.waitForFunction(() => window.inspected === 59)
  await page.evaluate(() => {
    run.end("Complete")
    const next = B3Activity.start({title:"Another",mode:"demo"})
    next.log("Sample","Example report")
    next.end("Ready")
  })
  await page.locator(".bm-trigger").click()
  await page.locator(".bm-dialog").getByText("Another",{exact:true}).waitFor()
  assert.equal(await page.locator(".bm-node").count(),0)
  assert.doesNotMatch(await page.locator(".bm-dialog").innerText(),/Layout 59|VMs|Ready to compare/)
  await page.keyboard.press("Escape")
  await page.locator(".bm-dialog").waitFor({state:"hidden"})
})

test("an open citation follows the passage across layouts and copies all its sources", async t => {
  const browser = await chromium.launch({channel:"chrome"})
  t.after(() => browser.close())
  const page = await browser.newPage({viewport:{width:1400,height:870}, permissions:["clipboard-read","clipboard-write"]})
  await page.addInitScript(()=>Object.defineProperty(navigator,"clipboard",{value:{
    writeText:async value=>{ window.copiedText = value }, readText:async()=>window.copiedText || ""
  }}))
  const report = {
    id:"example",title:"Compare sources",topic:"Compare sources",status:"completed",demo_mode:true,
    telemetry:{sample_kind:"reference"},angle:"Sample comparison",events:[],depth:"deep",
    report_markdown:"## Findings\n\nBoth reports describe the release. [1][2]",
    sources:[1,2].map(n=>({citation_index:n,title:"Report "+n,provider:"web",url:"https://example.org/"+n,
      evidence_type:"Saved note",evidence_excerpt:"Source material "+n}))
  }
  report.sources[0].evidence_type = "Page extract"
  report.sources[0].evidence_excerpt = "## Article\\n\\n[Source](https://example.org/path) with its own note [2]."
  await page.route("**/*", async route => {
    const path = new URL(route.request().url()).pathname
    if (path.startsWith("/api/")) {
      const json = path === "/api/dossiers/example" ? report : path === "/api/dossiers" ? {items:[report]} : {demo_mode:true}
      return route.fulfill({json})
    }
    const file = path === "/" ? "index.html" : path.slice(1)
    if (!/^[\w.-]+\.(?:html|js|css|woff2|svg)$/.test(file)) return route.abort()
    await route.fulfill({path:dir+file})
  })
  page.setDefaultTimeout(5000)
  await page.goto("https://example.test/#dossier=example")
  await page.locator("[data-guide-start]").click()
  const chip = page.locator(".cit-chip")
  await chip.first().click()
  assert.equal(await page.locator("#source-excerpt").innerText().then(t=>t.includes("Source with its own note [2].")),true)
  assert.equal(await page.locator("#source-excerpt a, #source-excerpt button").count(),0)
  await page.locator("#claim-refs button").nth(1).click()
  assert.equal(await page.locator("#source-excerpt").textContent(), "Source material 2")
  await page.locator("#copy-claim").click()
  await page.waitForFunction(async()=> (await navigator.clipboard.readText()).includes("https://example.org/2"))
  const content = await page.evaluate(()=>navigator.clipboard.readText())
  assert.match(content,/Both reports describe the release/)
  assert.equal((content.match(/https:\/\/example\.org/g)||[]).length,2)
  assert.match(content,/Saved note/)
  await page.setViewportSize({width:390,height:844})
  await page.locator("#source-reader:modal").waitFor()
  await page.keyboard.press("Escape")
  await page.locator("#source-reader").waitFor({state:"hidden"})
  assert.equal(await chip.nth(1).evaluate(el=>el===document.activeElement),true)
  assert.equal(await page.locator(".selected-passage").count(),0)
})

test("the first visit has a dismissible guide and the right project links", async t => {
  const browser = await chromium.launch({ channel: "chrome" })
  t.after(() => browser.close())
  const page = await browser.newPage({viewport: { width: 390, height: 844 }})
  page.setDefaultTimeout(3500)
  await page.route("https://guide.test/", r => r.fulfill({
    contentType: "text/html", body: "<!doctype html><span data-demo-guide></span>",
  }))
  async function visit() {
    await page.goto("https://guide.test/")
    for (const file of ["b3iq-ui.css", "b3iq-controls.css"]) await page.addStyleTag({path: dir + file})
    await page.addScriptTag({path: dir + "b3iq-controls.js"})
    await page.waitForSelector(".b3-guide-toggle")
  }
  await visit()
  const guide = page.getByRole("dialog")
  await guide.waitFor()
  assert.equal(await guide.getByRole("listitem").count(), 3)
  const repo = "https://github.com/b3-fun/b3-deep-research"
  const href = name => guide.getByRole("link", {name}).getAttribute("href")
  assert.equal(await href("B3IQ home"), "https://b3iq.org/")
  assert.equal(await href("View on GitHub"), repo)
  assert.equal(await href("All templates"), "https://b3iq.org/platform/templates")
  assert.equal(new URL(await href("Deploy on B3IQ")).searchParams.get("repo"), repo)
  await page.keyboard.press("Escape")
  await guide.waitFor({state:"hidden"})
  await visit()
  assert.equal(await guide.count(), 0)
  await page.getByRole("button", {name:"Demo guide"}).click()
  await guide.locator("[data-guide-start]").click()
  await guide.waitFor({state:"hidden"})
  await page.addInitScript(() => Object.defineProperty(window, "localStorage", {
    get() { throw new Error("Storage unavailable") },
  }))
  await visit()
  await guide.getByRole("button", { name:"Close guide" }).click()
  await guide.waitFor({state:"hidden"})
})
