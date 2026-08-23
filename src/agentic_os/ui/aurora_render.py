"""Aurora panel: static shell + JSON state. The shell loads into the WKWebView
once per panel lifetime; data arrives via applyState() so the WebGL aurora
never restarts. No AppKit/WebKit imports here."""
from __future__ import annotations

import html as html_mod

from ..board import BoardModel

_CSS = """
  * { box-sizing: border-box; margin: 0; }
  html, body { height: 100%; }
  body { font: 14px/1.5 -apple-system, "SF Pro Text", sans-serif;
         background: #000; color: rgba(235,238,245,.92); overflow: hidden; }
  .panel { position: relative; width: 100vw; height: 100vh; background: #010103; overflow: hidden; }
  #gl { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
  .panel::after {
    content: ""; position: absolute; inset: 0; z-index: 6; pointer-events: none;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='140' height='140' filter='url(%23n)' opacity='0.04'/%3E%3C/svg%3E");
  }
  .cols { position: absolute; inset: 0; z-index: 2; display: flex; justify-content: space-between; padding: 30px 26px; pointer-events: none; }
  .col { width: 24%; min-width: 220px; padding: 16px 18px; max-height: 100%; overflow-y: auto; pointer-events: auto;
         align-self: flex-start; background: rgba(5,5,10,.38);
         border: 1px solid rgba(255,255,255,.055); border-radius: 14px;
         backdrop-filter: blur(18px) saturate(130%);
         opacity: .5; transition: opacity .35s ease; }
  .col:hover { opacity: 1; }
  h2 { font: 600 10.5px/1 "SF Mono", ui-monospace, monospace; text-transform: uppercase;
       letter-spacing: .14em; color: rgba(235,238,245,.42); margin: 17px 0 9px; }
  h2:first-child { margin-top: 0; }
  .entry { padding: 6px 0 6px 12px; margin: 2px 0; border-left: 1px solid rgba(139,124,246,.65); }
  .free { color: rgba(235,238,245,.28); font-size: 12px; padding: 5px 0 5px 13px; }
  .time { font: 500 10.5px/1.6 "SF Mono", ui-monospace, monospace; color: rgba(178,166,255,.75); display: block; }
  .task { display: flex; gap: 10px; align-items: center; padding: 5px 0; }
  .box { width: 13px; height: 13px; flex: none; border-radius: 4px; cursor: pointer;
         border: 1px solid rgba(255,255,255,.2); background: rgba(255,255,255,.02); }
  .box.done { background: rgba(139,124,246,.65); border-color: rgba(139,124,246,.65); }
  .cat { font: 10.5px "SF Mono", ui-monospace, monospace; color: rgba(235,238,245,.35); }
  .ovd h2 { color: rgba(240,168,184,.8); }
  .note { color: rgba(235,238,245,.3); font-size: 12px; font-style: italic; }
  .proj { padding: 4px 0; color: rgba(235,238,245,.75); }
  .proj strong { font-weight: 600; color: rgba(235,238,245,.92); }
  .proj .cat { display: block; }
  .proj-head { display: flex; align-items: baseline; gap: 7px; cursor: pointer; }
  .proj-head::before { content: "▸"; font-size: 9px; color: rgba(235,238,245,.4);
         transition: transform .2s ease; }
  .proj:not(.collapsed) .proj-head::before { transform: rotate(90deg); }
  .cnt { font: 10.5px "SF Mono", ui-monospace, monospace; color: rgba(235,238,245,.35); }
  .proj.collapsed .proj-acts { display: none; }
  .due { font: 10.5px "SF Mono", ui-monospace, monospace; color: rgba(139,92,246,.75); }
  .nucleus { position: absolute; z-index: 3; left: 50%; top: 47%;
             transform: translate(-50%, -50%); width: min(560px, 50vw); text-align: center; }
  .kai-name { font: 700 13px/1 -apple-system, sans-serif; letter-spacing: .46em; text-transform: uppercase;
              padding-left: .46em;
              background: linear-gradient(90deg, #c4a5fd, #e879f9, #5eead4);
              -webkit-background-clip: text; background-clip: text; color: transparent; }
  .kai-line { margin-top: 18px;
              font: 480 clamp(19px, 1.9vw, 26px)/1.5 "New York", ui-serif, Georgia, serif;
              color: rgba(248,247,255,.97);
              text-shadow: 0 2px 18px rgba(0,0,0,.85), 0 0 42px rgba(139,92,246,.35);
              min-height: 3.1em; max-height: 9em; overflow-y: auto; }
  .kai-line .thinking { letter-spacing: .3em; color: rgba(196,165,253,.8); }
  .kai-line.swap { animation: swap .45s ease; }
  @keyframes swap { 0% { opacity: 0; transform: translateY(4px);} 100% { opacity: 1; transform: none;} }
  #pending { margin-top: 14px; }
  .pending { display: inline-flex; align-items: center; gap: 12px; margin: 4px 0;
             background: rgba(8,7,15,.62); border: 1px solid rgba(167,139,250,.28);
             border-radius: 11px; padding: 7px 14px; font-size: 13px;
             backdrop-filter: blur(18px) saturate(140%); }
  .pending button { border: 1px solid rgba(167,139,250,.6); background: rgba(139,92,246,.35);
                    color: rgba(240,240,250,.95); border-radius: 7px; padding: 3px 14px;
                    font-size: 12px; cursor: pointer; }
  .pending button:disabled { opacity: .5; cursor: default; }
  .capture { margin: 24px auto 0; max-width: 480px; display: flex; align-items: center; gap: 11px;
             background: rgba(8,7,15,.62); border: 1px solid rgba(167,139,250,.28);
             border-radius: 13px; padding: 3px 16px;
             backdrop-filter: blur(18px) saturate(140%);
             transition: border-color .25s ease, box-shadow .25s ease; }
  .capture:focus-within { border-color: rgba(196,165,253,.75);
                          box-shadow: 0 0 0 1px rgba(196,165,253,.25), 0 0 34px rgba(139,92,246,.28); }
  .capture input { flex: 1; background: none; border: 0; outline: 0; padding: 12px 0;
                   font: 400 14.5px/1.4 -apple-system, "SF Pro Text", sans-serif;
                   color: rgba(240,240,250,.95); caret-color: #c4a5fd; }
  .capture input::placeholder { color: rgba(235,238,245,.38); }
  .dot { width: 8px; height: 8px; border-radius: 50%; flex: none;
         background: linear-gradient(135deg, #a78bfa, #4fd1c5);
         animation: pulse 3.5s ease-in-out infinite; }
  @keyframes pulse { 0%,100% { box-shadow: 0 0 7px rgba(167,139,250,.45);} 50% { box-shadow: 0 0 15px rgba(167,139,250,.9);} }
  @media (prefers-reduced-motion: reduce) { .dot { animation: none; } .kai-line.swap { animation: none; } }

  /* week strip + tomorrow peek — see tomorrow without an LLM round-trip */
  .week-strip { display: flex; gap: 5px; margin: 0 0 10px; }
  .wd { flex: 1; text-align: center; padding: 5px 2px; border-radius: 8px;
        background: rgba(255,255,255,.03); }
  .wd.busy { background: rgba(139,124,246,.16); }
  .wd-label { display: block; font: 500 9px "SF Mono", ui-monospace, monospace;
              color: rgba(235,238,245,.4); text-transform: uppercase; }
  .wd-count { display: block; font: 600 11px "SF Mono", ui-monospace, monospace;
              color: rgba(235,238,245,.75); margin-top: 2px; }
  .wd.busy .wd-count { color: rgba(178,166,255,.9); }
  .peek { color: rgba(235,238,245,.45); font-size: 11.5px; margin: 0 0 12px; font-style: italic; }

  /* overdue count badge */
  .badge { margin-left: 6px; font: 600 10px "SF Mono", ui-monospace, monospace;
           background: rgba(240,168,184,.16); color: rgba(240,168,184,.9);
           border: 1px solid rgba(240,168,184,.35); border-radius: 999px; padding: 1px 7px; }

  /* defer chips — roll a task to today/tomorrow/Saturday, no confirm needed */
  .defer-chips { display: inline-flex; gap: 4px; margin-left: 8px; opacity: 0;
                 transition: opacity .15s ease; }
  .task:hover .defer-chips { opacity: 1; }
  .chip { font: 500 9.5px "SF Mono", ui-monospace, monospace; color: rgba(235,238,245,.55);
          background: rgba(255,255,255,.05); border: 1px solid rgba(255,255,255,.12);
          border-radius: 999px; padding: 1px 7px; cursor: pointer; }
  .chip:hover { color: rgba(94,234,212,.95); border-color: rgba(94,234,212,.5); }

  /* project Manage visibility toggle */
  .manage-btn { font: 600 9.5px "SF Mono", ui-monospace, monospace; color: rgba(235,238,245,.4);
                background: rgba(255,255,255,.04); border: 1px solid rgba(255,255,255,.1);
                border-radius: 999px; padding: 1px 8px; cursor: pointer; margin-left: 6px; }
  .manage-btn.active { color: rgba(94,208,197,.9); border-color: rgba(94,208,197,.4);
                        background: rgba(94,208,197,.12); }
  #manage-list { display: none; margin: 4px 0 10px; }
  #manage-list.open { display: block; }
  .pm-row { display: flex; align-items: center; gap: 8px; padding: 3px 0; cursor: pointer; }
  .pm-check { width: 12px; height: 12px; flex: none; border-radius: 3px;
              border: 1px solid rgba(255,255,255,.25); }
  .pm-row.visible .pm-check { background: rgba(94,208,197,.55); border-color: rgba(94,208,197,.55); }
  .pm-name { font-size: 12px; color: rgba(235,238,245,.7); }
"""

_JS = """
const line = document.getElementById('line');
const say = document.getElementById('say');
const sched = document.getElementById('schedule');
const tasks = document.getElementById('tasks');
const pend = document.getElementById('pending');

function post(msg){ window.webkit.messageHandlers.board.postMessage(msg); }

function swapLine(html){
  line.innerHTML = html;
  line.classList.remove('swap'); void line.offsetWidth; line.classList.add('swap');
}
function applyState(s){
  sched.innerHTML = s.schedule_html;
  tasks.innerHTML = s.tasks_html;
  pend.innerHTML = s.pending_html;
  if (s.line_html !== null) { swapLine(s.line_html); armNudge(); }
  applyManageState();
}
function showThinking(msg){
  line.innerHTML = msg
    ? '<span class="thinking">' + msg + '</span>'
    : '<span class="thinking">&middot; &middot; &middot;</span>';
}
function focusSay(){ say.focus(); }
function completeTask(el){
  post({action: "complete_task", category: el.dataset.category,
        index: parseInt(el.dataset.index, 10)});
  el.classList.add('done');
}
function toggleProj(el){ el.parentElement.classList.toggle('collapsed'); }
function confirmPending(el){
  post({action: "confirm_pending", id: parseInt(el.dataset.id, 10)});
  el.disabled = true;
}
function deferTask(el){
  post({action: "defer_task", category: el.dataset.category,
        index: parseInt(el.dataset.index, 10), when: el.dataset.when});
  el.closest('.task').style.opacity = .4;
}
// manageOpen survives across applyState() pushes (e.g. after toggling one
// project) — without it, every board rebuild would silently re-close the
// Manage list mid-click.
let manageOpen = false;
function toggleManage(){
  manageOpen = !manageOpen;
  applyManageState();
}
function applyManageState(){
  const list = document.getElementById('manage-list');
  const btn = document.getElementById('manageBtn');
  if (list) list.classList.toggle('open', manageOpen);
  if (btn) btn.classList.toggle('active', manageOpen);
}
function toggleProjectVis(el){
  post({action: "toggle_project", stem: el.dataset.stem});
}
say.addEventListener('keydown', e => {
  if (e.key === 'Enter' && say.value.trim()) {
    post({action: "say", text: say.value.trim()});
    say.value = '';
  }
});

/* she initiates: one calm nudge after 40s of silence */
const NUDGES = [
  "Still around? No rush — I'm here when you are.",
  "Quiet night. Say the word if you want the plate.",
  "Take your time. I keep the lights on either way.",
];
let nudgeTimer, ni = 0;
function armNudge(){
  clearTimeout(nudgeTimer);
  nudgeTimer = setTimeout(() => { swapLine(NUDGES[ni++ % NUDGES.length]); }, 40000);
}

/* ---- aurora arc shader (v5, verbatim) ---- */
const canvas = document.getElementById('gl');
const gl = canvas.getContext('webgl', { alpha: false, antialias: false });

const VSRC = `
attribute vec2 p;
void main(){ gl_Position = vec4(p, 0., 1.); }
`;
const FSRC = `
precision mediump float;
uniform vec2 u_res;
uniform float u_t;
float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p){
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3. - 2. * f);
  return mix(mix(hash(i), hash(i + vec2(1.,0.)), f.x),
             mix(hash(i + vec2(0.,1.)), hash(i + vec2(1.,1.)), f.x), f.y);
}
float fbm(vec2 p){
  float v = 0., a = .5;
  for(int i = 0; i < 4; i++){
    v += a * noise(p);
    p = p * 2.03 + vec2(17., 9.);
    a *= .5;
  }
  return v;
}
void main(){
  vec2 uv = gl_FragCoord.xy / u_res;
  float asp = u_res.x / u_res.y;
  vec2 c = vec2((uv.x - .5) * asp, uv.y - .47);
  float t = u_t * .06;
  float breathe = .82 + .18 * sin(u_t * .4);
  float curveY = .30 - .10 * c.x * c.x;
  float d = c.y - curveY;
  float drift = fbm(vec2(c.x * 2.1 + t, t * .5)) * 1.5;
  float rays  = fbm(vec2(c.x * 10.5 + drift, d * 1.1 - t * .8));
  rays = pow(rays, 1.7) * 1.6;
  float above = smoothstep(.10, .0, d);
  float below = smoothstep(-.32, -.05, d);
  float band = above * below;
  float centreW = .2 + .8 * exp(-c.x * c.x * 1.5);
  float curtain = band * rays * breathe * centreW;
  float r = length(c * vec2(.85, 1.4));
  float core = exp(-r * r * 3.2) * .32 * breathe;
  float sweep = clamp(uv.x + .12 * sin(t * 2.), 0., 1.);
  vec3 violet  = vec3(.545, .361, .965);
  vec3 magenta = vec3(.851, .275, .937);
  vec3 teal    = vec3(.196, .861, .779);
  vec3 arcCol = mix(violet, magenta, smoothstep(.0, .55, sweep));
  arcCol = mix(arcCol, teal, smoothstep(.55, 1., sweep));
  vec3 col = vec3(.003, .003, .009);
  col += arcCol * curtain * 2.0;
  col += mix(violet, teal, sweep) * core * .5;
  float d2 = c.y - (curveY + .13);
  float rays2 = fbm(vec2(c.x * 4.2 - drift, d2 * 1.4 + t));
  col += mix(teal, violet, sweep) * smoothstep(.09, .0, abs(d2)) * rays2 * .25 * breathe;
  float vig = smoothstep(1.25, .45, length(vec2(c.x * .72, c.y * 1.1)));
  col *= vig;
  col = max(col - .008, 0.);
  gl_FragColor = vec4(col, 1.);
}
`;
function compile(type, src){
  const s = gl.createShader(type);
  gl.shaderSource(s, src); gl.compileShader(s);
  if(!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(s));
  return s;
}
const prog = gl.createProgram();
gl.attachShader(prog, compile(gl.VERTEX_SHADER, VSRC));
gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FSRC));
gl.linkProgram(prog); gl.useProgram(prog);
const buf = gl.createBuffer();
gl.bindBuffer(gl.ARRAY_BUFFER, buf);
gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 3,-1, -1,3]), gl.STATIC_DRAW);
const loc = gl.getAttribLocation(prog, 'p');
gl.enableVertexAttribArray(loc);
gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
const uRes = gl.getUniformLocation(prog, 'u_res');
const uT = gl.getUniformLocation(prog, 'u_t');
function resize(){
  /* half-res render — GPU-cheap, upscale blur is free softness */
  const w = canvas.clientWidth / 2, h = canvas.clientHeight / 2;
  canvas.width = w; canvas.height = h;
  gl.viewport(0, 0, w, h);
  gl.uniform2f(uRes, w, h);
}
resize();
addEventListener('resize', resize);

const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
let start, raf;
function frame(ts){
  if (start === undefined) start = ts;
  gl.uniform1f(uT, (ts - start) / 1000);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  if (!reduceMotion) raf = requestAnimationFrame(frame);
}
function pauseShader(){
  cancelAnimationFrame(raf); raf = undefined;
  clearTimeout(nudgeTimer);  /* no nudges into an invisible panel */
}
function resumeShader(){
  if (raf === undefined) raf = requestAnimationFrame(frame);
  armNudge();
}
document.addEventListener('visibilitychange', () => {
  document.hidden ? pauseShader() : resumeShader();
});
raf = requestAnimationFrame(frame);
armNudge();
post({action: "ready"});
"""


def _esc(text: str) -> str:
    return html_mod.escape(str(text))


_DEFER_LABELS = (("today", "today"), ("tomorrow", "tmrw"), ("saturday", "sat"))


def _render_week_strip(model: BoardModel) -> str:
    """Today + next 6 days with event counts, plus a one-line tomorrow peek —
    seeing tomorrow no longer costs an LLM round-trip via list_events."""
    if model.week_error:
        return '<div class="note">week unavailable</div>'
    chips = "".join(
        f'<div class="wd{" busy" if wd.event_count else ""}">'
        f'<span class="wd-label">{_esc(wd.label)}</span>'
        f'<span class="wd-count">{wd.event_count}</span></div>'
        for wd in model.week
    )
    peek = f'<div class="peek">Tomorrow: {_esc(model.tomorrow_peek)}</div>'
    return f'<div class="week-strip">{chips}</div>{peek}'


def _render_schedule(model: BoardModel) -> str:
    week_html = _render_week_strip(model)
    if model.calendar_error:
        return week_html + '<div class="note">calendar unavailable</div>'
    parts = ["<h2>Today</h2>"]
    for e in model.timeline:
        time_str = f"{e.start:%H:%M}&ndash;{e.end:%H:%M}"
        if e.kind == "event":
            parts.append(
                f'<div class="entry"><span class="time">{time_str} &middot; '
                f"{_esc(e.calendar_name)}</span>{_esc(e.title)}</div>"
            )
        else:
            parts.append(f'<div class="free">{time_str} — free</div>')
    if len(parts) == 1:
        parts.append('<div class="note">no events today</div>')
    return week_html + "".join(parts)


def _task_row(cat: str, idx: int, task, show_due: bool = False, show_defer: bool = False) -> str:
    due = (
        f' <span class="due">{task.due.strftime("%a")} {task.due.day}</span>'
        if show_due and task.due is not None
        else ""
    )
    defer = ""
    if show_defer:
        chips = "".join(
            f'<span class="chip" data-category="{_esc(cat)}" data-index="{idx}" '
            f'data-when="{when}" onclick="deferTask(this)">{label}</span>'
            for when, label in _DEFER_LABELS
        )
        defer = f'<span class="defer-chips">{chips}</span>'
    return (
        f'<div class="task"><span class="box" data-category="{_esc(cat)}" '
        f'data-index="{idx}" onclick="completeTask(this)"></span>'
        f'<span>{_esc(task.text)} <span class="cat">{_esc(cat)}</span>{due}</span>{defer}</div>'
    )


def _render_manage_list(all_projects: list[tuple[str, str, bool]]) -> str:
    if not all_projects:
        return ""
    rows = "".join(
        f'<div class="pm-row{"" if hidden else " visible"}" data-stem="{_esc(stem)}" '
        f'onclick="toggleProjectVis(this)"><span class="pm-check"></span>'
        f'<span class="pm-name">{_esc(title)}</span></div>'
        for stem, title, hidden in all_projects
    )
    return f'<div id="manage-list">{rows}</div>'


def _render_tasks(model: BoardModel) -> str:
    badge = f'<span class="badge">{len(model.overdue)}</span>' if model.overdue else ""
    parts = [f'<div class="ovd"><h2>Overdue{badge}</h2>']
    if model.overdue:
        parts.extend(_task_row(c, i, t, show_defer=True) for c, i, t in model.overdue)
    else:
        parts.append('<div class="note">nothing overdue</div>')
    parts.append("</div><h2>Due today</h2>")
    if model.due_today:
        parts.extend(_task_row(c, i, t, show_defer=True) for c, i, t in model.due_today)
    else:
        parts.append('<div class="note">nothing due</div>')
    parts.append("<h2>Upcoming</h2>")
    if model.upcoming:
        parts.extend(_task_row(c, i, t, show_due=True) for c, i, t in model.upcoming)
    else:
        parts.append('<div class="note">nothing this week</div>')
    parts.append(
        '<h2>Projects<span class="manage-btn" id="manageBtn" '
        'onclick="toggleManage()">Manage</span></h2>'
    )
    if model.project_actions:
        for _stem, name, actions in model.project_actions:
            acts = "".join(f'<span class="cat">{_esc(a)}</span>' for a in actions)
            parts.append(
                f'<div class="proj collapsed"><div class="proj-head" onclick="toggleProj(this)">'
                f'<strong>{_esc(name)}</strong><span class="cnt">{len(actions)}</span></div>'
                f'<div class="proj-acts">{acts}</div></div>'
            )
    else:
        parts.append('<div class="note">no project actions</div>')
    parts.append(_render_manage_list(model.all_projects))
    return "".join(parts)


def _render_pending(pending: list[tuple[int, str]]) -> str:
    return "".join(
        f'<div class="pending"><span>{_esc(desc)}</span>'
        f'<button data-id="{pid}" onclick="confirmPending(this)">Confirm</button></div>'
        for pid, desc in pending
    )


def render_state(
    model: BoardModel,
    line_html: str | None,
    pending: list[tuple[int, str]],
) -> dict:
    """JSON-able payload for the shell's applyState(). line_html=None means
    'leave Kai's line untouched' (board refreshes mid-conversation)."""
    return {
        "schedule_html": _render_schedule(model),
        "tasks_html": _render_tasks(model),
        "line_html": line_html,
        "pending_html": _render_pending(pending),
    }


def render_shell() -> str:
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>{_CSS}</style></head>
<body>
<div class="panel">
  <canvas id="gl"></canvas>
  <div class="cols">
    <div class="col" id="schedule"></div>
    <div class="col" id="tasks"></div>
  </div>
  <div class="nucleus">
    <div class="kai-name">Kai</div>
    <div class="kai-line" id="line"></div>
    <div id="pending"></div>
    <label class="capture"><span class="dot"></span>
      <input id="say" type="text"
             placeholder="talk to me — !date @client #tag saves a task"
             autocomplete="off"></label>
  </div>
</div>
<script>{_JS}</script>
</body></html>"""
