# B3IQ template controls

This folder contains local shadcn/ui components adapted to B3IQ’s app colors, focus treatment and type scale. React runs only at the individual controls. The app, its server and exported files need no additional package install or CDN.

## Development

Run these commands from this directory with Node 22 or newer.

```sh
npm ci
npm run build
npm test
npm run test:browser
```

The browser test uses installed Chrome and local markup. It makes no inference requests. Commit the source, lockfile and regenerated `b3iq-controls.js` and `b3iq-controls.css` in the app’s static directory together. Tailwind v4 scans the component source only and omits Preflight to preserve the host layout.

## Usage

Load the controls stylesheet after the existing app styles, and the script before the activity panel and app. Use `b3-input`, `b3-textarea`, `b3-checkbox`, `b3-radio-group` with `b3-radio` children, or `b3-select` with options. Always include an accessible name. Close every tag explicitly. Mount before querying controls.

```html
<label for="topic">Question</label>
<b3-textarea id="topic" name="question" required></b3-textarea>
<b3-select id="mode" aria-label="Mode">
  <option value="quick">Quick</option>
  <option value="deep">Deep</option>
</b3-select>
```

```js
B3UI.mount()
const mode = document.getElementById("mode")
mode.addEventListener("change", () => console.log(mode.value))
B3UI.setOptions(mode, [{ value: "quick", label: "Quick" }])
const remove = await B3UI.confirm({
  title: "Delete this run?",
  description: "Its results will be removed from history.",
  confirmLabel: "Delete",
  destructive: true,
})
```

Call `B3UI.unmount(container)` before replacing form markup and `B3UI.mount(container)` afterwards. The id follows the visible field or trigger. Checkbox and select triggers expose `.checked` and `.value`. Listen on the trigger, or use `FormData` to read named fields. Radix uses hidden elements for native form submission. Use `B3UI.alert` for acknowledgements and `B3UI.cn` for conditional classes. `cn` combines `clsx` and `tailwind-merge`.

### Inspect a run

Open **Map** on the activity bar to follow the tools used for a request. Select a
step to filter the trace or switch to **Timeline** for the full sequence. For
parallel tasks, select a worker to see its state and open its result when available.
Only measured values appear in the live view. A missing price means unknown.

Call `run.log(tool, message, {detail, tone})` with public summaries only. Use
`run.snapshot({agents, vms, released, costUsd})` for observed metrics. Agents
have a stable key, label, group, status and optional detail, duration in ms and
inspect callback. Keep secrets, raw responses and user source out of the log.
Activity is local to the page, with up to 10 recent runs and 160 events each.

### First visit

The app header mounts the guide at `[data-demo-guide]`. Edit `src/demo.ts` to change the steps and repository, then rebuild the controls. The repository also sets the deploy link and the browser storage key. Closing the guide remembers the choice on this origin. Use **Guide** to reopen it.
