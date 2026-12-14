import "./guide"
import { attachMap } from "./run-map"
// Mount the same shadcn controls in static and server-rendered templates.
// The public API uses DOM values so forms, keyboard shortcuts and labels still work.
import { createRoot, type Root } from "react-dom/client"
import { flushSync } from "react-dom"
import { Input } from "./input"
import { Textarea } from "./textarea"
import { Checkbox } from "./checkbox"
import { RadioGroup, RadioGroupItem } from "./radio-group"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./select"
import { alert, confirm } from "./alert-dialog"
import { cn } from "./utils"

interface Choice { value: string; label: string; disabled?: boolean }
const menus = new WeakMap<Element, (choices: Choice[], selected?: string) => void>()
const roots = new WeakMap<Element, () => void>()
const props: Record<string, string> = {
  class: "className", autocomplete: "autoComplete", maxlength: "maxLength", minlength: "minLength",
  autofocus: "autoFocus", readonly: "readOnly", spellcheck: "spellCheck", inputmode: "inputMode",
  tabindex: "tabIndex", autocapitalize: "autoCapitalize", enterkeyhint: "enterKeyHint",
}
const flags = new Set(["disabled", "checked", "required", "hidden", "autofocus", "readonly", "multiple"])

function attributes(el: Element): Record<string, string | boolean> & {value?: string; name?: string; required?: boolean} {
  return Object.fromEntries(Array.from(el.attributes)
    .filter(a => a.name !== "style" && !a.name.startsWith("on"))
    .map(a => [props[a.name] || a.name, flags.has(a.name) || a.value]))
}
function choices(el: Element, selector: string): Choice[] {
  return Array.from(el.querySelectorAll(selector), item => ({
    value: item.getAttribute("value") ?? item.textContent.trim(),
    label: item.textContent.trim(), disabled: item.hasAttribute("disabled"),
  }))
}
function change(target: HTMLElement) {
  for (const type of ["input", "change"]) target.dispatchEvent(new Event(type, { bubbles: true }))
}
function mountField(el: HTMLElement) {
  const host = document.createElement("span")
  host.dataset.b3Ui = ""
  host.style.display = "contents"
  el.replaceWith(host)
  // Radix synchronizes hidden form fields for FormData. Expose a single event
  // from the button to delegated listeners, including when no form exists.
  if (el.matches("b3-select,b3-checkbox,b3-radio-group")) {
    for (const type of ["input","change"]) host.addEventListener(type, event => {
      if (event.target instanceof Element && event.target.matches("input,select")) event.stopPropagation()
    })
  }
  const root = createRoot(host)
  const listeners = new AbortController()
  roots.set(host, () => {
    listeners.abort()
    root.unmount()
  })
  const {value, checked, ...attrs} = attributes(el)
  function render(component: React.ReactNode) {
    flushSync(() => root.render(component))
  }
  function onReset(reset: () => void) {
    host.closest("form")?.addEventListener("reset", event => {
      queueMicrotask(() => { if (!event.defaultPrevented && host.isConnected) reset() })
    }, {signal: listeners.signal})
  }
  const dialog = host.closest("dialog") ?? undefined
  switch (el.localName) {
    case "b3-input":
      render(<Input {...attrs} defaultValue={value} />)
      break
    case "b3-textarea":
      render(<Textarea {...attrs} defaultValue={value ?? el.textContent} />)
      break
    case "b3-checkbox": {
      let current = !!checked
      const paint = () => render(<Checkbox {...attrs} checked={current} value={value ?? "on"}
        onCheckedChange={next => { update(next === true); change(box) }} />)
      function update(next: boolean) {
        current = !!next
        paint()
      }
      paint()
      const box = host.querySelector<HTMLButtonElement>('[role="checkbox"]')!
      if (attrs.name) box.name = attrs.name
      Object.defineProperty(box, "checked", {get: () => current, set: update})
      onReset(() => update(!!checked))
      break
    }
    case "b3-radio-group": {
      const items = choices(el, "b3-radio")
      const initial = value ?? items[0]?.value
      let current = initial
      function update(next: string) {
        current = next
        render(<RadioGroup {...attrs} value={current} onValueChange={v => { update(v); change(group) }}>
          {items.map(item => <RadioGroupItem key={item.value} value={item.value} disabled={item.disabled}>{item.label}</RadioGroupItem>)}
        </RadioGroup>)
      }
      update(initial)
      const group = host.querySelector<HTMLElement>('[role="radiogroup"]')!
      Object.defineProperty(group, "value", {get: () => current, set: update})
      onReset(() => update(initial))
      break
    }
    case "b3-select": {
      let items = choices(el, "option")
      const initial = value ?? el.querySelector("option[selected]")?.getAttribute("value") ?? items[0]?.value ?? ""
      let current = initial
      const {name, required, ...trigger} = attrs
      // Radix reserves an empty item value for clearing. Preserve the public
      // empty string (e.g. "Saved builds") while presenting it as a choice.
      const encode = (v: string) => v === "" ? "__b3_empty" : v
      function update(next: string) {
        current = String(next)
        render(<Select name={name} required={required} value={encode(current)}
          onValueChange={v => { update(v === "__b3_empty" ? "" : v); change(button) }}>
          <SelectTrigger {...trigger}>
            <SelectValue>{items.find(item => item.value === current)?.label ?? ""}</SelectValue>
          </SelectTrigger>
          <SelectContent container={dialog} collisionPadding={8}>
            {items.map(item => <SelectItem key={item.value} value={encode(item.value)} disabled={item.disabled}>{item.label}</SelectItem>)}
          </SelectContent>
        </Select>)
      }
      update(initial)
      const button = host.querySelector<HTMLButtonElement>('[role="combobox"]')!
      Object.defineProperty(button, "value", {get: () => current, set: update})
      menus.set(button, (next, selected) => {
        items = next
        const desired = String(selected ?? current)
        update(items.some(item => item.value === desired) ? desired : items.find(item => !item.disabled)?.value ?? "")
      })
      onReset(() => update(initial))
    }
  }
  if (el.style.cssText) (host.firstElementChild as HTMLElement).style.cssText = el.style.cssText
}
function mount(parent: ParentNode = document) {
  parent.querySelectorAll<HTMLElement>("b3-input,b3-textarea,b3-select,b3-checkbox,b3-radio-group").forEach(mountField)
}
function unmount(parent: ParentNode) {
  for (const host of parent.querySelectorAll("[data-b3-ui]")) {
    roots.get(host)?.()
    roots.delete(host)
  }
}
function setOptions(trigger: Element, options: Choice[], selected?: string) {
  const update = menus.get(trigger)
  if (!update) throw new TypeError("Mount the select before updating its options")
  update(options.map(item => ({...item, value: String(item.value)})), selected)
}
Object.assign(window, { B3UI: { cn, attachMap, mount, unmount, setOptions, confirm, alert } })
