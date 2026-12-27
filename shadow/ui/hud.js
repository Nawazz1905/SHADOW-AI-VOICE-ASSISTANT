"use strict";
const $ = id => document.getElementById(id);
let state = {}, open = "", tab = "Approvals", coreMode = "idle", level = 0, busy = false;
const el = (tag, props = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) key.startsWith("on") ? node.addEventListener(key.slice(2), value) : key in node && key !== "list" ? node[key] = value : node.setAttribute(key, value);
  node.append(...kids.filter(kid => kid !== null && kid !== undefined && kid !== false));
  return node;
};
const when = ts => ts ? new Date(ts * 1000).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
const words = text => String(text || "").replaceAll("_", " ");
let toastTimer;
const toast = text => { $("toast").textContent = text; $("toast").classList.add("on"); clearTimeout(toastTimer); toastTimer = setTimeout(() => $("toast").classList.remove("on"), 7000); };
function askPin(why) {
  return new Promise(done => {
    const pin = el("input", { type: "password", inputMode: "numeric", placeholder: "PIN", autocomplete: "off" });
    const box = el("dialog", { className: "card" }, el("strong", {}, why), el("form", { onsubmit: e => { e.preventDefault(); box.returnValue = "ok"; box.close("ok"); } }, pin, el("button", {}, "Continue"),
      el("button", { type: "button", className: "ghost", onclick: () => box.close("") }, "Cancel")));
    box.addEventListener("close", () => { box.remove(); done(box.returnValue === "ok" ? pin.value : ""); });
    document.body.append(box); box.showModal(); pin.focus();
  });
}
async function api(cmd, args = {}, quiet = false) {
  try {
    const reply = await (await fetch("/api", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cmd, ...args }) })).json();
    if (reply.ok) return reply.data;
    if (reply.need_pin && !quiet && !args.pin) { const pin = await askPin(reply.error); return pin ? api(cmd, { ...args, pin }) : undefined; }
    if (!quiet) toast(reply.error);
  } catch { if (!quiet) toast("SHADOW is not answering. Is it running?"); }
  return undefined;
}
const act = (cmd, args, done) => async event => {
  const button = event?.currentTarget; if (button) button.disabled = true;
  const result = await api(cmd, typeof args === "function" ? args() : args);
  if (button) button.disabled = false;
  if (result === undefined) return;
  if (done) done(result);
  await refresh(true);
};
const button = (label, cmd, args, done, cls = "") => el("button", { type: "button", className: cls, onclick: act(cmd, args, done) }, label);
const title = (text, sub) => [el("h2", {}, text), el("p", {}, sub)];
const sure = (question, handler) => event => { if (confirm(question)) handler(event); };
const seen = new Set();
// Approving is possible only after the whole request has been on screen.
function request(a) {
  const pre = el("pre", {}, a.preview), note = el("div", { className: "warn" }, "Scroll to the end of the details to approve.");
  const ok = button("Approve", "approve", { id: a.id, hash: a.args_hash }, r => toast(`${r.status}: ${r.text}`.slice(0, 400)), "good");
  const check = () => { if (pre.clientHeight && pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 4) seen.add(a.id); ok.disabled = !seen.has(a.id); note.hidden = !ok.disabled; };
  ok.disabled = !seen.has(a.id); note.hidden = true; pre.tabIndex = 0; pre.addEventListener("scroll", check); requestAnimationFrame(check);
  return { pre, note, ok };
}
const empty = text => el("p", {}, text);

let planDay = "";
const shift = (iso, by) => { const d = new Date(iso + "T12:00"); d.setDate(d.getDate() + by); return d.toLocaleDateString("sv"); };
const nice = (iso, opts) => new Date(iso + "T12:00").toLocaleDateString([], opts);
async function drawPlan(slot) {
  const p = await api("plan", { day: planDay }, true); if (!p) { slot.replaceChildren(empty("The planner is not answering.")); return; }
  const go = day => () => { planDay = day === p.today ? "" : day; drawPlan(slot); }, again = r => { if (r) toast(r); };
  const done = p.items.filter(i => i.done).length, change = (i, act_) => ["plan_change", { id: i.id, day: p.day, do: act_ }];
  const card = i => {
    const now = p.day === p.today && !i.done && i.start && i.start <= p.now && i.minutes && p.now < new Date(new Date(`2000-01-01T${i.start}`).getTime() + i.minutes * 60000).toTimeString().slice(0, 5);
    const slotEdit = el("div");
    const edit = () => { if (slotEdit.childElementCount) return slotEdit.replaceChildren(); const day = el("input", { type: "date", value: p.day, "aria-label": "Day" }), at = el("input", { type: "time", value: i.start, "aria-label": "Time" }), long = el("input", { type: "number", min: 0, max: 1440, step: 5, value: i.minutes || "", placeholder: "min", className: "short", "aria-label": "Minutes" });
      slotEdit.replaceChildren(el("form", { onsubmit: e => { e.preventDefault(); act("plan_change", { id: i.id, day: p.day, do: "move", to_day: day.value, start: at.value, minutes: +long.value || 0 }, again)({}); } }, day, at, long, el("button", {}, "Move"),
        i.days ? el("button", { type: "button", className: "ghost", onclick: sure(`Remove "${i.title}" from every day?`, act("plan_change", { id: i.id, day: p.day, do: "delete_all" }, again)) }, "Remove every one") : null)); };
    return el("div", { className: "slot" + (i.done ? " done" : "") + (now ? " now" : "") }, el("div", { className: "at" }, i.start || "any time"),
      el("div", { className: "what" }, el("div", { className: "row" },
        el("input", { type: "checkbox", checked: i.done, "aria-label": `Done: ${i.title}`, onchange: act(...change(i, i.done ? "open" : "done")) }),
        el("div", { className: "grow" }, el("strong", {}, i.title), el("div", { className: "dim" }, [now && "now", i.minutes && `${i.minutes} min`, i.days && (i.days.length === 7 ? "every day" : "repeats"), i.kind === "reminder" && "reminder"].filter(Boolean).join(", "))),
        i.kind === "plan" ? el("button", { type: "button", className: "ghost small", onclick: edit }, "Move") : null,
        el("button", { type: "button", className: "ghost small", "aria-label": `Remove ${i.title}`, title: i.days ? "Remove on this day" : "Remove", onclick: act(...change(i, "delete"), again) }, "✕")), slotEdit)); };
  const name = el("input", { placeholder: "What's the plan?", className: "grow", "aria-label": "What", required: true }), at = el("input", { type: "time", "aria-label": "Time" }), long = el("input", { type: "number", min: 0, max: 1440, step: 5, placeholder: "min", className: "short", "aria-label": "Minutes" }),
    often = el("select", { "aria-label": "Repeat" }, ...[["", "Once"], [nice(p.day, { weekday: "short" }), "Every week"], ["weekdays", "Mon to Fri"], ["daily", "Every day"]].map(([value, text]) => el("option", { value }, text)));
  often.options[1].value = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"][new Date(p.day + "T12:00").getDay()];
  slot.replaceChildren(
    el("div", { className: "week" }, el("button", { type: "button", className: "ghost", "aria-label": "Week before", onclick: go(shift(p.day, -7)) }, "‹"),
      ...p.week.map(d => el("button", { type: "button", className: "day" + (d.day === p.today ? " today" : ""), "aria-current": d.day === p.day ? "date" : "false", onclick: go(d.day) }, el("small", {}, nice(d.day, { weekday: "short" })), el("b", {}, String(+d.day.slice(8))), el("i", { style: `--n:${d.all ? d.done / d.all : 0}`, className: d.all ? "has" : "" }))),
      el("button", { type: "button", className: "ghost", "aria-label": "Week after", onclick: go(shift(p.day, 7)) }, "›")),
    el("div", { className: "row" }, el("h3", { className: "grow" }, p.day === p.today ? "Today" : nice(p.day, { weekday: "long", day: "numeric", month: "long" })), p.items.length ? el("span", { className: "dim" }, `${done} of ${p.items.length} done`) : null,
      p.day !== p.today ? el("button", { type: "button", className: "ghost small", onclick: go(p.today) }, "Today") : null,
      p.items.some(i => !i.done && !i.days && i.kind === "plan") ? el("button", { type: "button", className: "ghost small", onclick: act("plan_change", { id: "", day: p.day, do: "carry" }, again) }, "Move open ones to next day") : null),
    el("div", { className: "bar" }, el("i", { style: `width:${p.items.length ? done / p.items.length * 100 : 0}%` })),
    ...(p.items.length ? p.items.map(card) : [empty("Nothing planned yet. Add something below, or tell me: \"plan my day\".")]),
    el("form", { className: "card planadd", onsubmit: e => { e.preventDefault(); act("plan_add", { title: name.value, day: p.day, start: at.value, minutes: +long.value || 0, every: often.value }, again)({}); name.value = ""; name.blur(); } }, name, at, long, often, el("button", { className: "good" }, "Add")));
}

async function drawLife(slot) {
  const p = await api("life", {}, true); if (!p) { slot.replaceChildren(empty("The tracker is not answering.")); return; }
  const told = r => toast(r), tell = text => button(text[0], "life_say", { text: text[1] }, told, "small");
  const show = { smoke: n => String(n), water: n => `${+(n / 1000).toFixed(2)} L`, money: n => "₹" + Math.round(n).toLocaleString("en-IN") };
  const count = (kind, name, under, ...quick) => { const c = p.counts[kind], top = Math.max(1, ...c.week, kind === "water" ? c.goal : 0), over = c.goal && kind !== "water" && c.today > c.goal;
    return el("div", { className: "card meter" }, el("div", { className: "row" }, el("div", { className: "grow" }, el("div", { className: "dim" }, name), el("b", { className: over ? "warn" : "" }, show[kind](c.today)), el("div", { className: "dim" }, under(c))),
      el("div", { className: "spark", role: "img", "aria-label": `Last 7 days: ${c.week.map(show[kind]).join(", ")}` }, ...c.week.map((n, i) => el("i", { style: `--h:${Math.max(3, n / top * 100)}%`, className: i === 6 ? "on" : "", title: `${nice(p.days[i], { weekday: "short" })}: ${show[kind](n)}` })))),
      el("div", { className: "row" }, ...quick.map(tell))); };
  const line = el("input", { className: "grow", placeholder: "spent 200 on lunch, or: Ravi's birthday is 12 March", "aria-label": "Log something" });
  slot.replaceChildren(
    count("water", "Water today", c => `goal ${show.water(c.goal)}`, ["+ glass", "drank 1 glass of water"], ["+ 500 ml", "drank 500 ml water"], ["Undo", "undo last water"]),
    count("smoke", "Cigarettes today", c => c.goal ? `limit ${c.goal}` : "no limit set", ["+ 1", "smoked 1 cigarette"], ["Undo", "undo last cigarette"]),
    count("money", "Spent today", c => `${show.money(c.month)} this month`, ["Undo", "undo last expense"]),
    p.money.length ? el("div", { className: "dim list" }, "This month: " + p.money.map(m => `${m.note || "other"} ${show.money(m.n)}`).join(", ")) : null,
    el("form", { onsubmit: e => { e.preventDefault(); if (line.value.trim()) act("life_say", { text: line.value }, told)({}); line.value = ""; line.blur(); } }, line, el("button", { className: "good" }, "Log")),
    p.streaks.length ? el("div", { className: "card pre" }, p.streaks.join("\n")) : null,
    el("div", { className: "card meter" }, el("div", { className: "row" }, el("div", { className: "grow" }, el("div", { className: "dim" }, "Last night's sleep"), el("b", {}, p.sleep.last || "not logged"), el("div", { className: "dim" }, "good night starts it, your first message ends it")),
      el("div", { className: "spark", role: "img", "aria-label": `Sleep in the last 7 days, hours: ${p.sleep.week.map(n => n.toFixed(1)).join(", ")}` }, ...p.sleep.week.map((n, i) => el("i", { style: `--h:${Math.max(3, Math.min(100, n * 10))}%`, className: i === 6 ? "on" : "", title: `${nice(p.days[i], { weekday: "short" })}: ${n.toFixed(1)} h` }))))),
    el("h3", {}, "Focus"), el("div", { className: "card" }, el("div", {}, p.focus.on || p.focus.text), el("div", { className: "row" }, ...(p.focus.on ? [["Stop", "stop focus"]] : [["25 min", "focus for 25 minutes"], ["50 min", "focus for 50 minutes"]]).map(tell))),
    el("h3", {}, "Money owed"), ...(p.owed.length ? p.owed.map(o => el("div", { className: "card row" }, el("strong", { className: "grow" }, o.text), tell(["Settled", o.say]))) : [empty("Nothing. Tell me: Ravi owes me 200 for pizza.")]),
    el("h3", {}, "Gym coach"), el("div", { className: "card pre" }, p.coach),
    el("h3", {}, "Birthdays and dates"), ...(p.dates.length ? p.dates.map(d => el("div", { className: "card row" }, el("strong", { className: "grow" }, d.name), el("span", { className: "dim" }, `${nice(d.on, { day: "numeric", month: "short" })}, ${d.away}`),
      el("button", { type: "button", className: "ghost small", "aria-label": `Remove ${d.name}`, onclick: sure(`Remove ${d.name}?`, act("date_delete", { id: d.id })) }, "✕"))) : [empty("None yet. Tell me: Ravi's birthday is 12 March.")]),
    el("h3", {}, "Flashcards"), ...(p.decks.length ? p.decks.map(d => el("div", { className: "card row" }, el("strong", { className: "grow" }, d.deck), el("span", { className: "dim" }, `${d.due || 0} due, ${d.n} cards`),
      el("button", { type: "button", className: "small", onclick: async () => { say("user", `quiz me on ${d.deck}`); reveal(""); const r = await api("chat", { text: `quiz me on ${d.deck}`, speak: $("speak").checked }); if (r) settle(r); } }, "Quiz me"),
      el("button", { type: "button", className: "ghost small", "aria-label": `Delete ${d.deck}`, onclick: sure(`Delete all cards of "${d.deck}"?`, act("deck_delete", { deck: d.deck })) }, "✕"))) : [empty("None yet. Tell me: quiz me on operating systems.")]));
}

let slots = {};  // the page before stays until the new one is there, so nothing jumps
const panels = {
  Tracker: () => { const slot = slots.Tracker ??= el("div"); drawLife(slot); return [...title("Tracker", "Water, smoking, money, sleep, focus, gym, dates and flashcards."), slot]; },
  Planner: () => { const slot = slots.Planner ??= el("div"); drawPlan(slot); return [...title("Planner", "Your days and weeks. Tell me what to plan, or add it here."), slot]; },
  Approvals: () => [...title("Approval Centre", "Nothing here happens until you approve it. No answer means no."),
    ...(state.approvals.length ? state.approvals.map(a => { const { pre, note, ok } = request(a); return el("div", { className: "card hot" },
      el("div", { className: "row" }, el("strong", { className: "grow" }, a.description), el("span", { className: "dim" }, `${words(a.agent)}, expires ${when(a.expires)}`)),
      a.reason ? el("div", { className: "dim" }, "Why: " + a.reason) : null, pre, note, a.consequences ? el("div", { className: "warn" }, a.consequences) : null,
      el("div", { className: "row" }, ok,
        button("Reject", "reject", { id: a.id }, null, "danger"),
        a.tool === "run_command" ? button("Allow this exact command for 30 days, until the project changes", "grant", { id: a.id }, () => toast("Saved. You still need to approve this request once."), "ghost") : null)); }) : [empty("Nothing is waiting for you.")])],
  Agents: () => [...title("Agents", `Up to ${state.capacity} background tasks can run with the memory that is free now.`),
    ...state.agents.map(a => el("div", { className: "card" }, el("div", { className: "row" }, el("div", { className: "grow" }, el("strong", {}, a.name), el("div", { className: "dim" }, a.role)),
      el("span", { className: a.activity ? "ok" : a.paused ? "warn" : "dim" }, a.activity ? words(a.activity) : a.paused ? "paused" : "idle"),
      a.id === "core" ? null : button(a.paused ? "Resume" : "Pause", "agent_pause", { agent: a.id, paused: !a.paused })),
      el("details", {}, el("summary", { className: "dim" }, `${a.tools.length} permitted tools`), el("div", { className: "dim" }, a.tools.map(words).join(", ")))))],
  Tasks: () => [...title("Task board", "Work by you and by the agents."), ...(state.tasks.length ? state.tasks.map(t => {
    const open = !["done", "failed", "cancelled"].includes(t.status), slot = el("div");
    return el("div", { className: "card" }, el("div", { className: "row" }, el("strong", { className: "grow" }, t.title), el("span", { className: t.status === "done" ? "ok" : t.status === "failed" ? "bad" : "dim" }, words(t.status))),
      el("div", { className: "dim" }, `${t.agent === "owner" ? "you" : words(t.agent)}, updated ${when(t.updated)}${t.deadline ? ", due " + when(t.deadline) : ""}`),
      open && t.agent !== "owner" ? el("div", { className: "bar" }, el("i", { style: `width:${t.progress}%` })) : null, t.blocker ? el("div", { className: "warn" }, t.blocker) : null,
      t.result || t.error ? el("pre", {}, t.result || t.error) : null,
      el("div", { className: "row" }, t.agent === "owner" && open ? button("Done", "task_done", { id: t.id }, null, "good") : null, t.status === "paused" && t.agent !== "owner" ? button("Continue", "task_resume", { id: t.id }) : null,
        open ? button("Cancel", "task_cancel", { id: t.id }, null, "ghost") : null,
        t.agent !== "owner" ? el("button", { type: "button", className: "ghost", onclick: async () => { const steps = await api("task_steps", { id: t.id }); if (steps) slot.replaceChildren(el("pre", {}, steps.map(s => `${when(s.ts)}  ${s.kind}  ${s.text}`).join("\n") || "No steps yet.")); } }, "Show steps") : null), slot);
  }) : [empty("No tasks yet. Ask SHADOW to do something.")]),
    el("h3", {}, "Daily routines"), ...Object.entries(state.routines).map(([id, r]) => { const at = el("input", { type: "time", value: r.time, "aria-label": "Time" }), goal = el("textarea", { value: r.goal, rows: 3, className: "grow", "aria-label": "Goal" });
      const save = on => act("routine", () => ({ agent: id, enabled: on, time: at.value, goal: goal.value }));
      return el("div", { className: "card" }, el("div", { className: "row" }, el("strong", { className: "grow" }, state.agents.find(a => a.id === id).name), el("span", { className: r.enabled ? "ok" : "dim" }, r.enabled ? "on" : "off")),
        el("form", { onsubmit: e => { e.preventDefault(); save(r.enabled)(); } }, at, goal, el("button", {}, "Save")), el("button", { type: "button", onclick: save(!r.enabled) }, r.enabled ? "Turn off" : "Turn on")); })],
  Memory: () => {
    const query = el("input", { placeholder: "Search memories, conversations and tasks", className: "grow" }), list = el("div"), name = el("input", { placeholder: "Title" }), body = el("input", { placeholder: "What should I remember?", className: "grow" });
    const load = async () => { const rows = await api("memories", { query: query.value }); if (rows) list.replaceChildren(...(rows.length ? rows.map(m => el("div", { className: "card" }, el("div", { className: "row" }, el("strong", { className: "grow" }, m.title), el("span", { className: "dim" }, `${m.layer || m.kind}${m.certainty ? ", " + m.certainty : ""}, ${m.date || when(m.updated)}`)),
      el("div", {}, m.content || m.text), m.source ? el("div", { className: "dim" }, "Source: " + m.source) : null, m.layer ? el("div", { className: "row" }, button("Delete", "memory_delete", { id: m.id }, () => { toast("Deleted. Conversations and backups may still mention it; see Security."); load(); }, "ghost")) : null)) : [empty("Nothing found.")])); };
    load(); setTimeout(drawGraph, 50);
    return [...title("Memory", "Everything I know. Correct a memory by saving it again with the same title."), el("form", { onsubmit: e => { e.preventDefault(); load(); } }, query, el("button", {}, "Search")),
      el("h3", {}, "Add or correct"), el("form", { onsubmit: async e => { e.preventDefault(); if (await api("memory_save", { title: name.value, content: body.value })) { name.value = body.value = ""; load(); } } }, name, body, el("button", {}, "Save")), el("h3", {}, "Results"), list,
      el("h3", {}, "Knowledge graph"), el("canvas", { id: "graph" })];
  },
  Projects: () => {
    const path = el("input", { placeholder: "C:\\Users\\you\\Projects", className: "grow" }), list = el("div");
    api("projects").then(rows => rows && list.replaceChildren(...(rows.length ? rows.map(p => el("div", { className: "card" }, el("strong", {}, p.name), el("div", { className: "dim" }, `${p.tech || "unknown technology"}, ${p.path}`), p.summary ? el("details", {}, el("summary", { className: "dim" }, "README"), el("pre", {}, p.summary)) : null)) : [empty("No projects found yet. Allow a folder, then scan.")])));
    return [...title("Projects and folders", "Agents can only see folders you allow here."), ...state.folders.map(f => el("div", { className: "card row" }, el("span", { className: "grow" }, f), button("Remove", "folder", { path: f, remove: true }, null, "ghost"))),
      el("form", { onsubmit: e => { e.preventDefault(); act("folder", { path: path.value }, () => { path.value = ""; })(); } }, path, el("button", {}, "Allow folder")), el("div", { className: "row" }, button("Scan for projects", "scan_projects", {})), el("h3", {}, "Found projects"), list];
  },
  "AI Providers": () => [...title("AI Providers", "Free models only. Add keys from accounts that have no billing enabled."),
    ...state.providers.map(p => {
      const key = el("input", { type: "password", placeholder: p.has_key ? "Replace key" : "Paste key", className: "grow", autocomplete: "off" }), free = el("input", { type: "checkbox" });
      return el("div", { className: "card" }, el("div", { className: "row" }, el("strong", { className: "grow" }, p.name), el("span", { className: p.state === "ready" ? "ok" : p.state === "error" ? "bad" : "dim" }, p.state + (p.latency_ms ? `, ${p.latency_ms} ms` : "") + (p.model ? `, ${p.model}` : ""))),
        el("div", { className: "dim" }, `${p.note} Get a key at ${p.key_url}. ${p.requests_today} of ${p.daily_cap} requests used today.`), p.error ? el("div", { className: "bad" }, p.error) : null,
        el("form", { onsubmit: e => { e.preventDefault(); act("provider_key", { id: p.id, key: key.value, free: free.checked }, r => toast(r.detail))(); } }, key, el("label", { className: "tick" }, free, "This account has no billing"), el("button", {}, "Save and test")),
        p.has_key ? el("div", { className: "row" }, el("label", { className: "tick" }, el("input", { type: "checkbox", checked: p.allow_private, onchange: async e => { const box = e.target; if (await api("provider_set", { id: p.id, allow_private: box.checked }) === undefined) box.checked = !box.checked; } }), "May receive private data (mail, files, memories, screen, voice recordings)"),
          button("Test", "provider_test", { id: p.id }, r => toast(r.detail), "ghost"), button(p.enabled ? "Disable" : "Enable", "provider_set", { id: p.id, enabled: !p.enabled }, null, "ghost"), button("Delete key", "provider_remove", { id: p.id }, null, "danger")) : null);
    }), button("Disconnect all AI providers", "providers_off", {}, null, "danger")],
  Integrations: () => {
    const token = el("input", { type: "password", placeholder: "Bot token from @BotFather", className: "grow", autocomplete: "off" }), file = el("input", { type: "file", accept: ".json" });
    return [...title("Integrations", "Connect once. Agents never see your credentials."),
      el("div", { className: "card" }, el("div", { className: "row" }, el("strong", { className: "grow" }, "Telegram"), el("span", { className: state.telegram.state === "connected" ? "ok" : "dim" }, state.telegram.state + (state.telegram.name ? `, @${state.telegram.name}` : ""))),
        el("div", { className: "dim" }, "For remote control, alerts and approvals. Create a bot with @BotFather, paste its token, then pair your account."),
        el("form", { onsubmit: e => { e.preventDefault(); act("telegram_token", { token: token.value })(); } }, token, el("button", {}, "Save")),
        el("div", { className: "row" }, button("Create pairing code", "telegram_pair", {}, code => toast(`Send this to your bot within 10 minutes:\n/pair ${code}`))),
        el("label", { className: "tick" }, el("input", { type: "checkbox", checked: state.telegram.details, onchange: async e => { const box = e.target; if (await api("telegram_details", { on: box.checked }) === undefined) box.checked = !box.checked; } }), "Send full details to Telegram. When off, you get a short notice and a button that shows the rest."),
        ...state.telegram.devices.map(d => el("div", { className: "row" }, el("span", { className: "grow" }, `Paired: ${d.name}, ${when(d.added)}`), button("Revoke", "device_revoke", { id: d.id }, null, "danger")))),
      el("div", { className: "card" }, el("strong", {}, "Google client file"), el("div", { className: "dim" }, "Needed once, before Gmail, Calendar, Classroom or YouTube. The setup guide explains how to create it for free."),
        el("form", { onsubmit: async e => { e.preventDefault(); if (file.files[0]) act("google_client", { json: await file.files[0].text() }, () => toast("Saved. You can delete the downloaded file."))(); } }, file, el("button", {}, "Save"))),
      ...[["gmail", "Gmail", "Read and draft mail. Sending always needs approval. It may be another Google account than the calendar."], ["calendar", "Google Calendar", "View and create events."], ["classroom", "Google Classroom", "Your assignments and due dates, read only. Use your university account."], ["youtube", "YouTube", "For the YouTube agent. Use the channel's own Google account."]].map(([id, name, text]) =>
        el("div", { className: "card" }, el("div", { className: "row" }, el("strong", { className: "grow" }, name), el("span", { className: state.google[id] === "connected" ? "ok" : "dim" }, state.google[id] + (state.google_as[id] ? `, ${state.google_as[id]}` : ""))), el("div", { className: "dim" }, text),
          el("div", { className: "row" }, button(state.google[id] === "connected" ? "Authorise again" : "Connect", "google_connect", { account: id }), state.google[id] === "connected" ? button("Disconnect", "google_disconnect", { account: id }, r => toast(r), "danger") : null)))];
  },
  System: () => { const s = state.system, meter = (name, value, text) => [el("div", { className: "row" }, el("span", { className: "grow" }, name), el("span", { className: "dim" }, text)), el("div", { className: "bar" }, el("i", { style: `width:${Math.min(100, value)}%` }))];
    return [...title("System", "Live from this laptop."), el("div", { className: "card" }, ...meter("Processor", s.cpu_percent, `${s.cpu_percent.toFixed(0)}%`), ...meter("Memory", s.ram_percent, `${s.ram_free_mb} MB free`), ...meter("Disk", s.disk_percent, `${s.disk_free_gb} GB free`),
      s.battery_percent === null ? null : el("div", {}, ...meter("Battery", s.battery_percent, `${s.battery_percent}%${s.charging ? ", charging" : ""}`)), el("div", { className: "dim" }, `SHADOW service uses ${s.shadow_mb} MB. Laptop on for ${s.uptime_hours} hours.`))]; },
  Activity: () => { const box = el("div"); api("activity").then(a => a && box.replaceChildren(
      el("p", { className: a.intact ? "ok" : "bad" }, a.intact ? "The audit log is intact." : "The audit log was altered."),
      el("h3", {}, "Agent collaboration"), a.links.length ? el("pre", {}, a.links.map(l => `${l.src} ${l.rel} ${l.dst}`).join("\n")) : empty("No agent has passed work to another yet."),
      el("h3", {}, "Sent to AI providers"), a.shared.length ? el("pre", {}, a.shared.map(s => `${when(s.ts)}  ${s.provider}  ${s.agent}  ${s.sensitivity}  ${s.chars ? s.chars + " characters" : ""}${s.redactions ? `, ${s.redactions} secrets removed` : ""}`).join("\n")) : empty("Nothing has been sent."),
      el("h3", {}, "Recent steps"), a.steps.length ? el("pre", {}, a.steps.map(s => `${when(s.ts)}  ${s.agent}  ${s.kind}  ${s.text.slice(0, 160)}`).join("\n")) : empty("No agent steps yet."),
      el("h3", {}, "Audit log"), el("pre", {}, a.audit.map(x => `${when(x.ts)}  ${x.actor}  ${x.event}  ${JSON.stringify(x.detail)}`).join("\n"))));
    return [...title("Activity and logs", "What was done, by whom, and what left the laptop."), box]; },
  Security: () => {
    const pin = el("input", { type: "password", inputMode: "numeric", placeholder: "New PIN, 6 to 12 digits", autocomplete: "new-password" }), old = el("input", { type: "password", inputMode: "numeric", placeholder: "Current PIN", autocomplete: "off" }), list = el("div");
    api("backups").then(rows => rows && list.replaceChildren(...(rows.length ? rows.map(b => el("div", { className: "row card" }, el("span", { className: "grow" }, b.name), el("span", { className: b.problem ? "bad" : "ok" }, b.problem || "verified"), b.problem ? null : button("Restore", "restore", { name: b.name }, r => toast(r), "ghost"))) : [empty("No backups yet.")])));
    return [...title("Security and backups", "The PIN protects Guest Mode, lockdown, restores and sensitive remote approvals."),
      el("div", { className: "card" }, el("strong", {}, state.has_pin ? "Change PIN" : "Set a PIN"), el("form", { onsubmit: e => { e.preventDefault(); act("pin", { new: pin.value, current: old.value }, () => toast("PIN saved."))(); } }, state.has_pin ? old : null, pin, el("button", {}, "Save"))),
      el("div", { className: "card" }, el("strong", {}, "Voice"), state.voice.error ? el("div", { className: "row" }, el("span", { className: "grow bad" }, state.voice.error), /muted/.test(state.voice.error) ? button("Unmute in Windows", "mic_unmute", {}, () => toast("The microphone is on again.")) : null) : null,
        state.voice.timing.first_sound ? el("div", { className: "dim" }, `Last spoken answer began ${state.voice.timing.first_sound} s after you stopped (understanding ${state.voice.timing.understanding} s, thinking ${state.voice.timing.first_words} s).`) : null,
        el("div", { className: "row" }, el("span", { className: "grow dim" }, `Microphone: ${state.voice.state}`), button(state.voice.danger_mode ? "Return to Base Mode" : "Enter Danger Mode", "voice", { danger_mode: !state.voice.danger_mode }))),
      voiceprint(),
      el("div", { className: "card row" }, el("div", { className: "grow" }, el("strong", {}, "Camera"), el("div", { className: "dim" }, "When on, I take one picture only when you ask me to look. Nothing is recorded.")), button(state.webcam ? "Turn camera off" : "Turn camera on", "webcam", { on: !state.webcam })),
      el("div", { className: "card row" }, el("div", { className: "grow" }, el("strong", {}, "Eyes"), el("div", { className: "dim" }, "The camera stays on, so I notice when you are back. That happens on this laptop and nothing is kept. A picture goes to the AI only when you ask about something you show."), state.eyes?.error ? el("div", { className: "dim" }, state.eyes.error) : null), button(state.eyes?.on ? "Stop watching" : "Start watching", "eyes", { on: !state.eyes?.on }, r => toast(r))),
      faces(),
      el("div", { className: "card" }, el("strong", {}, "Guest Mode"), el("p", {}, "Hides all personal data and tools until you enter your PIN."), button("Turn on Guest Mode", "guest_on", {}, r => toast(r))),
      el("div", { className: "card" }, el("strong", {}, "What stays on this laptop"),
        el("p", {}, "Memories, conversations and backups are not encrypted by SHADOW. Anyone who can use this Windows account, or remove the drive, can read them. Keys are encrypted."),
        el("label", { className: "row dim" }, "Keep conversations", el("select", { onchange: async e => { const days = +e.target.value; if (days && !confirm(`Delete conversations and finished agent tasks older than ${days} days, now and every day?`)) { e.target.value = state.retention_days; return; } if (await api("retention", { days }) === undefined) e.target.value = state.retention_days; else refresh(true); } },
          ...[[0, "until I delete them"], [30, "30 days"], [90, "90 days"], [365, "one year"]].map(([value, text]) => el("option", { value, selected: value === state.retention_days }, text)))),
          el("div", { className: "row", style: "margin-top:10px" },
          el("button", { type: "button", className: "danger", onclick: sure("Delete all conversations and finished agent tasks? Memories and your own tasks stay. This cannot be undone.", act("history_erase", {}, n => { $("chat").replaceChildren(); toast(`${n} messages deleted. Older backups still contain them.`); })) }, "Delete conversations"),
          el("button", { type: "button", className: "danger", onclick: sure("Make one fresh backup and delete all older backups and old copies of the database? You can then no longer go back to an earlier day.", act("backups_purge", {}, n => toast(`One fresh backup made, ${n} old copies deleted.`))) }, "Delete old backups"))),
      el("h3", {}, "Backups on this drive"), el("p", {}, "These do not protect against the drive itself failing. Copy an export to another device now and then. Restoring also brings back what you deleted since."), el("div", { className: "row" }, button("Back up now", "backup", {}, n => toast("Saved " + n)), button("Export all my data", "export", {}, f => toast("Saved to " + f)), button("Delete all credentials", "wipe_credentials", {}, r => toast(r), "danger")), list];
  },
};
function faces() {
  const name = el("input", { placeholder: "Name", className: "grow", autocomplete: "off" }), yes = el("input", { type: "checkbox" });
  return el("div", { className: "card" }, el("strong", {}, "Faces I know"), el("p", {}, "Optional. I take five pictures, keep only encrypted numbers about the face (biometric data), and use them when you ask who is there or send me a photo. A photo can fool this, so a face never unlocks anything."),
    ...state.faces.map(f => el("div", { className: "row" }, el("span", { className: "grow" }, `${f.name}, since ${when(f.added)}`), button("Forget", "face_delete", { name: f.name }, null, "ghost"))),
    el("form", { onsubmit: e => { e.preventDefault(); act("face_add", { name: name.value, consent: yes.checked }, () => { name.value = ""; toast("I will remember this face. The pictures are gone."); })(); } }, name, el("label", { className: "tick" }, yes, "It is me, or they agreed"), el("button", {}, "Look at me")),
    state.faces.length > 1 ? button("Forget all faces", "face_delete", {}, null, "danger") : null);
}
// Voice recognition: the wizard keeps its own place, so a refresh does not reset it.
let enrol = null;
function voiceprint() {
  const box = el("div", { className: "card", id: "voiceprint" }), redo = () => box.replaceWith(voiceprint());
  if (enrol) {
    const next = el("button", { type: "button", onclick: async () => { next.disabled = true; next.textContent = "Listening, read it now";
      const n = await api("enrol_record"); if (n) enrol.at = n;
      if (enrol.at >= enrol.phrases.length) { const r = await api("enrol_finish"); enrol = null; if (r) toast("Your voice is enrolled."); await refresh(true); return; } redo(); } }, "Record");
    box.append(el("strong", {}, `Your voice, phrase ${enrol.at + 1} of ${enrol.phrases.length}`), el("p", {}, "Press Record, then read this aloud in your normal voice:"), el("div", { className: "phrase" }, enrol.phrases[enrol.at]),
      el("div", { className: "row" }, next, button("Cancel", "enrol_cancel", {}, () => { enrol = null; }, "ghost")));
    return box;
  }
  const v = state.voice, start = async () => { const phrases = await api("enrol_start", { consent: true }); if (phrases) { enrol = { phrases, at: 0 }; redo(); } };
  box.append(el("strong", {}, "Your voice"), el("p", {}, v.enrolled ? "I know your voice. Other voices are treated as guests: no memories, files or actions. This is a convenience, not a lock: a good recording could fool it."
      : "Optional. You read ten sentences, and I keep an encrypted voiceprint on this laptop, which is biometric data. The recordings are not kept. Then other voices are treated as guests."),
    el("div", { className: "row" }, el("button", { type: "button", onclick: v.enrolled ? sure("Replace your voiceprint with a new one?", start) : sure("Store a voiceprint of your voice, encrypted, on this laptop?", start) }, v.enrolled ? "Enrol again" : "Enrol my voice"),
      v.enrolled ? button("Delete my voiceprint", "enrol_delete", {}, () => toast("Your voiceprint is deleted."), "danger") : null,
      v.enrolled ? button(v.owner_only === false ? "Treat other voices as guests" : "Answer every voice", "voice", { owner_only: v.owner_only === false }, null, "ghost") : null));
  return box;
}
const welcome = () => { const pin = el("input", { type: "password", inputMode: "numeric", placeholder: "New PIN, 6 to 12 digits", autocomplete: "new-password" });
  return [...title("Welcome. First, set a PIN", "It protects Guest Mode, lockdown, restores and everything that gives SHADOW more access. SHADOW stays closed until you set it."),
    el("form", { onsubmit: e => { e.preventDefault(); act("pin", { new: pin.value }, () => toast("PIN saved."))(); } }, pin, el("button", {}, "Save PIN"))]; };
const locked = () => { const pin = el("input", { type: "password", inputMode: "numeric", placeholder: "PIN", autocomplete: "off" }), lock = state.mode === "lockdown";
  return [...title(lock ? "Emergency lockdown" : "Guest Mode", lock ? "Agents are paused and remote control is off. Your data and tasks are safe." : "Personal data is hidden. The owner's PIN brings it back."),
    el("form", { onsubmit: e => { e.preventDefault(); act(lock ? "unlock" : "guest_off", { pin: pin.value })(); } }, state.has_pin ? pin : null, el("button", {}, lock ? "Restore SHADOW" : "Return to owner"))]; };

// Panels stay out of sight, and out of the page, until SHADOW is asked for them. "only" is a single panel without the others.
const must = () => !state.has_pin || !state.agents || state.mode === "lockdown";
function reveal(name, only = false) {
  if (String(name).startsWith("Board:")) { open = ""; renderNav(); renderPanel(); openBoard(name.slice(6)); return; }
  if (boardPage) closeBoard();
  if (name === "Voice") { reveal("Security"); $("voiceprint")?.scrollIntoView({ block: "center" }); return; }
  open = !name ? "" : only ? "only" : "all"; if (name in panels) tab = name;
  renderNav(); renderPanel(); $("panel").scrollTop = 0;
}
function renderNav() {
  const on = !!(state.mode && (open || must()));
  document.body.dataset.panel = on ? "on" : "off"; $("drawer").inert = !on; $("shut").hidden = must();
  $("nav").replaceChildren(...(open === "all" && !must() ? Object.keys(panels) : []).map(name => el("button", { type: "button", "aria-current": name === tab ? "page" : "false", onclick: () => reveal(name) }, name,
    name === "Approvals" && state.approvals.length ? el("span", { className: "badge" }, String(state.approvals.length)) : null)));
  const waiting = must() ? 0 : state.approvals.length;
  $("needs").hidden = !waiting || !!open; $("needs").textContent = waiting === 1 ? "One thing needs your OK" : `${waiting} things need your OK`;
}
const renderPanel = () => $("panel").replaceChildren(...(!state.mode ? [] : !state.has_pin ? welcome() : must() ? locked() : open ? panels[tab]() : []));
let shown = "";
async function refresh(force = false) {
  const next = await api("state", {}, true);
  if (!next) { $("corestate").textContent = "not connected"; return; }
  const modeChanged = next.mode !== state.mode;
  // Nothing the owner said may stay on screen for a guest, or the other way round.
  if (state.mode && (next.mode === "guest") !== (state.mode === "guest")) { $("chat").replaceChildren(); slots = {}; $("toast").classList.remove("on"); tab = "Approvals"; open = ""; }
  const first = !state.mode; state = next; $("eye").hidden = state.eyes?.state !== "watching"; document.body.dataset.mode = state.mode;
  if (first && state.panel) /^(Board:|Voice$)/.test(state.panel) ? setTimeout(() => reveal(state.panel)) : (open = "all", tab = state.panel);
  if (["idle", "listening"].includes(coreMode)) $("corestate").textContent = !state.online ? "no internet" : labels[coreMode];
  const s = state.system;
  $("line").textContent = [state.online ? "Online" : "No internet: AI work is paused", s && `memory ${s.ram_percent.toFixed(0)}%`, s && `processor ${s.cpu_percent.toFixed(0)}%`, state.telegram && `Telegram ${state.telegram.state}`].filter(Boolean).join("  |  ");
  const on = state.voice.wake_enabled && !state.voice.muted; const sick = on && state.voice.error; $("mic").title = sick ? state.voice.error : on ? "Listening for my name. Click to turn the microphone off." : "Microphone is off. Click to turn it on."; $("mic").setAttribute("aria-pressed", on); $("mic").className = "icon" + (sick ? " sick" : on ? " good" : "");
  if (!$("chat").childElementCount && state.history) for (const m of state.history) say(m.role === "user" ? "user" : m.channel === "notification" ? "note" : "ai", m.content);
  renderNav();
  boardTick();
  const key = JSON.stringify([tab, open, state.mode, state.approvals, state.tasks, state.agents, state.providers, state.telegram, state.google, state.folders, state.has_pin, state.voice, state.webcam, state.eyes, state.faces, state.retention_days, state.routines, state.plan, state.life, tab === "System" && s]);
  const typing = $("panel").contains(document.activeElement) && /INPUT|TEXTAREA/.test(document.activeElement.tagName);
  if (modeChanged || force || (key !== shown && !typing && !["Memory", "Activity"].includes(tab))) { shown = key; const top = $("panel").scrollTop; renderPanel(); $("panel").scrollTop = top; }
}
// The answer grows while it is written; the final text replaces it.
let live = null;
const grow = piece => { if (!live) { say("ai", ""); live = $("chat").lastChild; } live.textContent = (live.textContent + piece).trimStart(); $("chat").scrollTop = $("chat").scrollHeight; };
const settle = text => { if (live) { live.textContent = text; live = null; } else say("ai", text); };
const drop = () => { live?.remove(); live = null; };
function say(kind, text) { $("chat").append(el("div", { className: "msg " + kind }, text)); while ($("chat").childElementCount > 120) $("chat").firstChild.remove(); $("chat").scrollTop = $("chat").scrollHeight; }
$("ask").addEventListener("submit", async e => { e.preventDefault(); const text = $("text").value.trim(); if (!text || busy) return; $("text").value = ""; say("user", text); busy = true; const reply = await api("chat", { text, speak: $("speak").checked }); busy = false; if (reply) settle(reply); else drop(); refresh(); });
$("hush").addEventListener("click", act("say_stop", {}));
$("mic").addEventListener("click", act("wake", {}));
$("lock").addEventListener("click", sure("Lock everything down now? Agents stop, the phone is disconnected, and only your PIN brings me back.", act("lockdown", {})));
$("shut").addEventListener("click", () => reveal(""));
$("bclose").addEventListener("click", () => reveal(""));
$("needs").addEventListener("click", () => reveal("Approvals", true));
document.addEventListener("keydown", e => { if (e.key === "Escape" && (open || boardPage) && !document.querySelector("dialog")) reveal(""); });

async function drawGraph() {
  const canvas = $("graph"), g = await api("graph", {}, true); if (!canvas || !g) return;
  const w = canvas.width = canvas.clientWidth, h = canvas.height = canvas.clientHeight, c = canvas.getContext("2d");
  if (!g.nodes.length) { c.fillStyle = "#a596c9"; c.font = "14px Segoe UI"; c.fillText("The graph fills in as I learn about your projects and people.", 16, 30); return; }
  const pos = new Map(g.nodes.map((n, i) => [n.id, { ...n, x: w / 2 + Math.cos(i * 2.4) * Math.sqrt(i + 1) * 26, y: h / 2 + Math.sin(i * 2.4) * Math.sqrt(i + 1) * 20 }])), all = [...pos.values()];
  for (let step = 0; step < 140; step++) {
    for (const a of all) for (const b of all) if (a !== b) { const dx = a.x - b.x, dy = a.y - b.y, d = Math.max(30, dx * dx + dy * dy); a.x += dx / d * 24; a.y += dy / d * 24; }
    for (const e of g.edges) { const a = pos.get(e.src), b = pos.get(e.dst), dx = b.x - a.x, dy = b.y - a.y; a.x += dx * .02; a.y += dy * .02; b.x -= dx * .02; b.y -= dy * .02; }
    for (const a of all) { a.x = Math.min(w - 70, Math.max(20, a.x + (w / 2 - a.x) * .01)); a.y = Math.min(h - 20, Math.max(20, a.y + (h / 2 - a.y) * .01)); }
  }
  c.strokeStyle = "rgba(167,139,250,.4)"; for (const e of g.edges) { const a = pos.get(e.src), b = pos.get(e.dst); c.beginPath(); c.moveTo(a.x, a.y); c.lineTo(b.x, b.y); c.stroke(); }
  const colours = { project: "#a78bfa", technology: "#3fc7ff", person: "#ff7ad9", agent: "#46f0a5", memory: "#ffb84a" }; c.font = "12px Segoe UI";
  for (const a of all) { c.fillStyle = colours[a.kind] || "#fff"; c.beginPath(); c.arc(a.x, a.y, 5, 0, 7); c.fill(); c.fillStyle = "#efe8ff"; c.fillText(a.name.slice(0, 26), a.x + 8, a.y + 4); }
}

// An eclipse: she is the dark disc, and the light around her follows what she does. 30 frames a second, none while hidden.
const ctx = $("core").getContext("2d"), calm = matchMedia("(prefers-reduced-motion: reduce)").matches, N = 340;
const dust = Array.from({ length: N }, (_, i) => { const y = 1 - 2 * (i + .5) / N, r = Math.sqrt(1 - y * y), a = i * 2.39996; return { x: Math.cos(a) * r, y, z: Math.sin(a) * r, w: .7 + (i * 53 % 100) / 160 }; });
const MOODS = { base: [[147, 51, 234], [201, 140, 255], [109, 40, 217]], thinking: [[109, 60, 250], [170, 140, 255], [190, 70, 255]], speaking: [[178, 70, 255], [226, 160, 255], [140, 50, 240]], hearing: [[192, 80, 255], [236, 180, 255], [130, 70, 255]],
  danger: [[255, 60, 85], [255, 140, 70], [255, 50, 130]], guest: [[205, 165, 255], [240, 220, 255], [225, 150, 255]] };
const now3 = MOODS.base.map(c => [...c]), rgba = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
let last = 0, t = 0, pace = .5, swell = 0;
function frame(now) {
  requestAnimationFrame(frame); if (now - last < 32 || document.hidden) return; last = now;
  const mood = MOODS[["danger", "lockdown"].includes(state.mode) ? "danger" : state.mode === "guest" ? "guest" : coreMode === "transcribing" ? "thinking" : coreMode] || MOODS.base;
  now3.forEach((c, i) => c.forEach((_, k) => c[k] += (mood[i][k] - c[k]) * .06));  // colours and speed glide, they never jump
  pace += ((calm ? .1 : { idle: .5, listening: .8, hearing: 1.3, transcribing: 2, thinking: 2.4, speaking: 1.5 }[coreMode] || .5) - pace) * .05;
  t += .016 * pace; level *= .88; swell += (level - swell) * .35;
  const [one, two, three] = now3, R = 150 * (1 + .018 * Math.sin(t * 1.7) + swell * .16);
  ctx.globalCompositeOperation = "source-over"; ctx.clearRect(0, 0, 860, 860); ctx.save(); ctx.translate(430, 430);
  ctx.globalCompositeOperation = "lighter";
  const halo = ctx.createRadialGradient(0, 0, R * .8, 0, 0, 425); halo.addColorStop(0, rgba(one, .5 + swell * .3)); halo.addColorStop(.22, rgba(one, .17)); halo.addColorStop(.55, rgba(two, .045)); halo.addColorStop(1, rgba(two, 0)); ctx.fillStyle = halo; ctx.fillRect(-430, -430, 860, 860);
  const turn = t * .35, cs = Math.cos(turn), sn = Math.sin(turn), dot = (p, front) => { const x = p.x * cs - p.z * sn, z = p.x * sn + p.z * cs, y = p.y * .94 - z * .34, d = p.y * .34 + z * .94; if (d > 0 !== front) return;
    const far = R * (1.5 + p.w * .42 + swell * .5 + .05 * Math.sin(t * 2 + p.w * 40)), k = 1 + d * .22, size = (.8 + p.w * 1.1) * k; ctx.fillStyle = rgba(p.w > 1.1 ? three : p.w > .95 ? two : one, (.2 + .5 * (d + 1) / 2) * p.w); ctx.beginPath(); ctx.arc(x * far * k, y * far * k, size, 0, 6.3); ctx.fill(); };
  for (const p of dust) dot(p, false);
  for (let i = 0; i < 6; i++) {  // the corona: ribbons of light that breathe with her voice
    const c = now3[i % 3], way = i % 2 ? 1 : -1, high = 9 + i * 5 + swell * (46 + i * 14); ctx.beginPath();
    for (let k = 0; k <= 120; k++) { const a = k / 120 * 6.28319, r = R + 3 + i * 5 + high * (.5 + .5 * Math.sin(a * (2 + i % 3) + t * way * (1.1 + i * .17) + i)) * (.62 + .38 * Math.sin(a * 3 - t * 1.4 * way + i * 2)); ctx[k ? "lineTo" : "moveTo"](Math.cos(a) * r, Math.sin(a) * r); }
    ctx.fillStyle = rgba(c, .1); ctx.fill(); ctx.lineWidth = 1.4; ctx.strokeStyle = rgba(c, .5 - i * .05); ctx.stroke(); }
  ctx.globalCompositeOperation = "source-over";
  const dark = ctx.createRadialGradient(-R * .3, -R * .35, R * .1, 0, 0, R); dark.addColorStop(0, "#130b24"); dark.addColorStop(.7, "#080411"); dark.addColorStop(1, "#04020a"); ctx.fillStyle = dark; ctx.beginPath(); ctx.arc(0, 0, R, 0, 6.3); ctx.fill();
  ctx.globalCompositeOperation = "lighter";
  const rim = ctx.createLinearGradient(Math.cos(t * .6) * R, Math.sin(t * .6) * R, -Math.cos(t * .6) * R, -Math.sin(t * .6) * R); rim.addColorStop(0, "rgba(255,255,255,.95)"); rim.addColorStop(.3, rgba(two, .7)); rim.addColorStop(.7, rgba(one, .35)); rim.addColorStop(1, rgba(three, .8));
  ctx.strokeStyle = rim; ctx.lineWidth = 2.2; ctx.beginPath(); ctx.arc(0, 0, R, 0, 6.3); ctx.stroke();
  const gx = Math.cos(t * .6) * R, gy = Math.sin(t * .6) * R, glint = ctx.createRadialGradient(gx, gy, 0, gx, gy, 62); glint.addColorStop(0, "rgba(255,255,255,.85)"); glint.addColorStop(.2, rgba(two, .4)); glint.addColorStop(1, rgba(two, 0)); ctx.fillStyle = glint; ctx.fillRect(gx - 62, gy - 62, 124, 124);  // the "diamond ring" of an eclipse
  if (swell > .02 || coreMode === "thinking") for (let i = 0; i < 3; i++) { ctx.beginPath(); for (let x = -R * .62; x <= R * .62; x += 6) { const e = 1 - (x / R / .62) ** 2; ctx[x > -R * .62 ? "lineTo" : "moveTo"](x, Math.sin(x * .045 * (1 + i * .3) + t * 7 + i * 2) * e * e * (coreMode === "thinking" ? 7 : 6 + swell * 90)); } ctx.lineWidth = 1.6; ctx.strokeStyle = rgba(now3[i], .55); ctx.stroke(); }
  for (const p of dust) dot(p, true);
  ctx.restore();
}
requestAnimationFrame(frame);
// The newest message stays in view while the layout changes around it.
new ResizeObserver(() => { $("chat").scrollTop = $("chat").scrollHeight; }).observe($("chat"));
const labels = { idle: "here", listening: "listening", hearing: "i hear you", transcribing: "one second", thinking: "thinking", speaking: "" };
let soon, quiet; const refreshSoon = () => { clearTimeout(soon); soon = setTimeout(refresh, 250); };
function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = e => { const { kind, data } = JSON.parse(e.data);
    if (kind === "camera") { if (data) toast("Camera is on: taking one picture."); } else if (kind === "core") { coreMode = data; $("corestate").textContent = labels[data] ?? data; $("hush").hidden = data !== "speaking"; } else if (kind === "level") { level = Math.min(1, data * 3); $("hush").hidden = false; } else if (kind === "mic") { $("heard").classList.add("on"); $("heard").firstChild.style.width = data * 100 + "%"; clearTimeout(quiet); quiet = setTimeout(() => $("heard").classList.remove("on"), 1500); if (coreMode === "hearing") level = Math.max(level, data * .6); }
    else if (kind === "panel") { if (!must()) reveal(data); }
    else if (kind === "stage") Stage.load();
    else if (kind === "bunny") { if (boardPage === "calendar") { drawMonth(slots.BoardMonth); Scene.joy(); } }
    else if (kind === "delta") grow(data);
    else if (kind === "transcript") { drop(); say("user", data); } else if (kind === "reply") settle(data); else if (kind === "notice") { say("note", data.text); if (data.urgent) toast(data.text); refreshSoon(); }
    else if (kind !== "telemetry") refreshSoon(); };
  ws.onopen = () => Stage.load();
  ws.onclose = () => setTimeout(connect, 3000);
}
$("eye").onclick = async () => { toast(await api("eyes", { on: false })); refresh(true); };
connect(); refresh(); setInterval(refresh, 5000);
