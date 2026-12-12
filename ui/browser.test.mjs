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
