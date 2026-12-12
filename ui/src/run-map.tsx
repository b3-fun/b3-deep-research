import { useEffect, useMemo, useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import { Dialog } from "radix-ui"
import { Activity, ArrowUpRight, Box, Boxes, Check, ChevronRight, CircleAlert, GitFork, Globe, List, Network, ScanSearch, SquareTerminal, X } from "lucide-react"
import { cn } from "./utils"

interface Entry {
  tool: string
  message: string
  tone: string
  detail: string
  at: number
}
interface Agent {
  key: string
  label: string
  group?: string
  status: string
  detail?: string
  ms?: number
  inspect?: () => void
}
interface Run {
  number: number
  title: string
  mode: string
  done: boolean
  summary?: string
  elapsed: () => number
  events: Entry[]
  agents: Agent[]
  vms?: number
  released?: number
  costUsd?: number
}
const seconds = (value: number) => value<1000 ? Math.round(value)+" ms" : (value/1000).toFixed(1)+" s"
const dollars = (value:number) => value>0 && value<0.0001 ? "<$0.0001" : "$"+value.toFixed(value>=1?2:4)
function tone(status: string) {
  if (/failed|error|timeout|rejected|cancel|blocked/i.test(status)) return "error"
  if (/fallback|partial|warning|degraded|skipped/i.test(status)) return "warning"
  if (/success|pass|ready|completed|finished|succeeded|done|verified|released|won/i.test(status)) return "success"
  if (/waiting|queued|pending|idle|scheduled/i.test(status)) return "quiet"
  return "running"
}
function StepIcon({tool}:{tool:string}) {
  const Glyph = /fork|branch|swarm/i.test(tool)?GitFork:/vm|sandbox|workspace/i.test(tool)?Box:
    /http|web|browser|scrape|fetch/i.test(tool)?Globe:/test|review|check|verify/i.test(tool)?ScanSearch:
    /result/i.test(tool)?Check:/infer|model|agent/i.test(tool)?Boxes:SquareTerminal
  return <Glyph size={16} aria-hidden />
}

function Team({agents,active,choose}:{agents:Agent[];active:Agent;choose:(a:Agent)=>void}) {
  // Concentric rings keep the touch targets separated for groups up to 64.
  const n=agents.length
  const groups = n<=10?[n]:n<=26?[Math.floor(n*.38),Math.ceil(n*.62)]:n<=44?[8,14,n-22]:[9,14,19,n-42]
  const center = 256
  const points=useMemo(()=>{
    const positions:{x:number;y:number}[]=[]
    const rings=n<=10?[157]:n<=26?[111,196]:n<=44?[96,157,218]:[86,132,178,224]
    groups.forEach((count,r)=>{
      for(let i=0;i<count;i++){
        const a=2*Math.PI*(i+(r%2)*.45)/count-Math.PI/2
        positions.push({x:center+rings[r]*Math.cos(a),y:center+rings[r]*Math.sin(a)})
      }
    })
    return positions
  },[n])
  const completed=agents.filter(a=>tone(a.status)==="success").length
  return <div className="bm-orbit" data-density={n<=10?"low":n<=26?"medium":"high"}>
    <svg aria-hidden viewBox="0 0 512 512" className="bm-tracks">
      {[80,138,196,250].map(r=><circle key={r} cx={256} cy={256} r={r}/>)}
      {points.map((p,i)=><line key={i} x1={256} y1={256} x2={p.x} y2={p.y}
        data-tone={tone(agents[i].status)} data-active={agents[i]===active}/>)}
    </svg>
    <div className="bm-hub"><Boxes size={21}/><b>{completed}/{n}</b></div>
    {agents.map((a,i)=><button type="button" key={a.key} title={a.label}
      aria-pressed={a===active} aria-label={a.label+" · "+a.status}
      className="bm-node" data-tone={tone(a.status)} onClick={()=>choose(a)}
      style={{left:points[i].x/5.12+"%",top:points[i].y/5.12+"%"}}>
      <span>{String(i+1).padStart(2,"0")}</span>
      {n<=6 && <small>{a.label}</small>}
    </button>)}
  </div>
}
function Flow({events,pick,selected}:{events:Entry[];pick:(tool:string)=>void;selected:string}) {
  const stages = new Map<string,Entry[]>()
  for(const e of events) {
    if(!stages.has(e.tool)) stages.set(e.tool,[])
    stages.get(e.tool)!.push(e)
  }
  return <div className="bm-steps">
    {Array.from(stages,([tool,items])=>{
      const last=items[items.length-1]
      return <button key={tool} type="button" onClick={()=>pick(tool)} aria-pressed={selected===tool} data-tone={last.tone}>
        <span className="bm-mark"><StepIcon tool={tool} /></span>
        <span className="bm-text"><b>{tool}</b><small>{last.message}</small></span>
        <time>{seconds(items[0].at)}</time><ChevronRight size={14}/>
      </button>
    })}
    {!events.length && <p>Waiting for the first event…</p>}
  </div>
}
function Trace({events}:{events:Entry[]}) {
  return <ol className="bm-trace">
    {events.map((e,i)=><li key={i} data-tone={e.tone}>
      <time>+{seconds(e.at)}</time>
      <div><strong>{e.tool}</strong><p>{e.message}</p>{e.detail&&<small>{e.detail}</small>}</div>
    </li>)}
  </ol>
}

function Inspector({run,close}:{run:Run;close:()=>void}) {
  const [view,setView]=useState<"map"|"timeline">("map")
  const [agent,setAgent]=useState("")
  const [tool,setTool]=useState("")
  const [clock,tick]=useState(run.elapsed)
  const list=useRef<HTMLDivElement>(null)
  const active=run.agents.find(a=>a.key===agent)??run.agents[0]
  const detail = active && run.agents.length>0 && view==="map"
  const live = run.mode==="live"
  const label=live ? run.done?"Run log":"Live" : run.mode==="sample"?"Example":"Simulation"
  useEffect(()=>{
    if(run.done)return
    const id=setInterval(()=>tick(run.elapsed()),250)
    return ()=>clearInterval(id)
  },[run.done,run.number,run.elapsed])
  function choose(a:Agent) {
    setAgent(a.key)
    const i=run.agents.indexOf(a)
    list.current?.children[i]?.scrollIntoView({block:"nearest"})
  }
  const cost=run.costUsd
  return <div className="bm-layout">
    <div className="bm-top">
      <div>
        <Dialog.Title className="bm-title">{run.title}</Dialog.Title>
        <Dialog.Description className="bm-sub">{label} · {seconds(run.done?run.elapsed():clock)}{run.summary?" · "+run.summary:""}</Dialog.Description>
      </div>
      <Dialog.Close className="b3-btn b3-btn-raised" data-icon="" type="button" aria-label="Close run inspector"><X size={16}/></Dialog.Close>
    </div>
    <div className="bm-tools">
      <div className="b3-seg" role="group" aria-label="Run view">
        <button type="button" aria-pressed={view==="map"} onClick={()=>setView("map")}><Network size={14}/>Map</button>
        <button type="button" aria-pressed={view==="timeline"} onClick={()=>setView("timeline")}><List size={14}/>Timeline</button>
      </div>
      <div className="bm-metrics">
        {run.agents.length>0 && <span><b>{run.agents.length}</b> agents</span>}
        {live && run.vms != null && <span><b>{run.vms}</b> VMs</span>}
        {live && run.released != null && <span><b>{run.released}</b> released</span>}
        {live && cost != null && <span aria-label="Reported cost">{dollars(cost)}</span>}
        <span>{run.events.length} events</span>
      </div>
    </div>
    <div className={cn("bm-work",view==="timeline" && "bm-time-view")}>
      {view==="timeline" ? <Trace events={run.events}/> : detail ? <>
        <div className="bm-graph"><Team agents={run.agents} active={active} choose={choose}/></div>
        <aside className="bm-rail">
          <div className="bm-focus" data-tone={tone(active.status)}>
            <div className="bm-status"><i/>{active.status}{active.ms!=null && <time>{seconds(active.ms)}</time>}</div>
            <h3>{active.label}</h3>
            {active.group&&<small>{active.group}</small>}
            {active.detail&&<p>{active.detail}</p>}
            {active.inspect && <button type="button" className="b3-btn b3-btn-raised" data-size="sm"
              onClick={()=>{close(); requestAnimationFrame(()=>active.inspect?.())}}>Inspect output <ArrowUpRight size={14}/></button>}
          </div>
          <div className="bm-index" ref={list} aria-label="Agents">{run.agents.map((a,i)=>
            <button key={a.key} type="button" aria-pressed={a===active} onClick={()=>setAgent(a.key)} data-tone={tone(a.status)}>
              <span>{String(i+1).padStart(2,"0")}</span><b>{a.label}</b>{tone(a.status)==="error"?<CircleAlert size={14}/>:<i/>}
            </button>)}</div>
        </aside>
      </> : <>
        <Flow events={run.events} selected={tool} pick={t=>setTool(t===tool?"":t)}/>
        <aside className="bm-rail">
          <div className="bm-caption"><Activity size={15}/>{tool||"All events"}
            {tool && <button type="button" className="b3-btn b3-btn-quiet" data-size="xs" onClick={()=>setTool("")}>Clear</button>}</div>
          <Trace events={run.events.filter(e=>!tool||e.tool===tool)}/>
        </aside>
      </>}
    </div>
  </div>
}

function RunMap({run,hold}:{run:Run;hold:()=>void}) {
  const [open,setOpen]=useState(false)
  const inspecting = useRef(false)
  return <Dialog.Root open={open} onOpenChange={v=>{if(v) hold();setOpen(v)}}>
    <Dialog.Trigger type="button" className="b3-btn b3-btn-raised bm-trigger" data-size="xs"
      aria-label="Inspect run" title="Inspect run">
      <Network size={14}/><span>{run.agents.length||"Map"}</span>
    </Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Overlay data-slot="dialog-overlay" className="bm-backdrop"/>
      <Dialog.Content aria-label="Run inspector" data-slot="dialog-content" className="bm-dialog"
        onCloseAutoFocus={e=>{if(inspecting.current)e.preventDefault();inspecting.current=false}}>
        <Inspector key={run.number} run={run} close={()=>{inspecting.current=true;setOpen(false)}}/>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}

export function attachMap(host:HTMLElement,hold:()=>void) {
  const root=createRoot(host)
  return (run:Run)=>root.render(<RunMap run={{...run}} hold={hold}/>)
}
