"use strict";
// The whiteboard, the showcase and the New Year countdown. Hidden until asked for. Every word goes in as plain text.
const Stage = (() => {
  const NS = "http://www.w3.org/2000/svg", root = $("teach");
  let shown = null, before = new Set(), title = "", stopSky = null, asked = 0;
  const s = (tag, props = {}, ...kids) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(props)) if (v !== undefined && v !== false) n.setAttribute(k, v); n.append(...kids.filter(Boolean)); return n; };
  const say = async text => { root.classList.add("busy"); const r = await api("chat", { text, speak: $("speak").checked }, true); root.classList.remove("busy"); if (r === undefined) toast("That didn't work. Try again."); };

  // -- drawings -------------------------------------------------------------
  function svg(wide, high, ...kids) {
    return s("svg", { viewBox: `0 0 ${wide} ${high}`, class: "drawing", role: "img" }, s("defs", {}, ...["", "on"].map(k => s("marker", { id: "tip" + k, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 5, markerHeight: 5, orient: "auto-start-reverse", class: "tip " + k }, s("path", { d: "M0 0L10 5L0 10z" })))), ...kids);
  }
  function graph(b, mark, seen) {
    const R = 34, at = {}, wide = Math.max(R, ...b.nodes.map(n => n.label.length * 5 + 16));
    const xs = b.nodes.map(n => n.at[0]), ys = b.nodes.map(n => n.at[1]), top = Math.min(...ys), gapX = 150 + (wide - R) * 1.6, gapY = 150;
    for (const n of b.nodes) at[n.id] = [110 + (n.at[0] - Math.min(...xs)) * gapX, 120 + (n.at[1] - top) * gapY];
    const W = 220 + (Math.max(...xs) - Math.min(...xs)) * gapX, H = 230 + (Math.max(...ys) - top) * gapY, has = new Set(b.edges.map(e => e.from + "\n" + e.to)), out = [];
    const rx = id => { const n = b.nodes.find(x => x.id === id); return Math.max(R, n.label.length * 5 + 16); };
    for (const e of b.edges) {
      const key = `e${e.from}\n${e.to}\n${e.label}`, fresh = !seen.has(key), [x1, y1] = at[e.from], [x2, y2] = at[e.to], hot = mark.has(e.label) || mark.has(e.from + e.to) || mark.has(`${e.from}-${e.to}`), cls = "edge" + (fresh ? " new" : "") + (hot ? " on" : ""); let d, lx, ly;
      if (e.from === e.to) { d = `M${x1 - 14} ${y1 - R + 3}C${x1 - 42} ${y1 - R - 52} ${x1 + 42} ${y1 - R - 52} ${x1 + 14} ${y1 - R + 3}`; [lx, ly] = [x1, y1 - R - 47]; }
      else {
        const dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy), nx = dy / len, ny = -dx / len, steps = Math.abs(dx) / gapX;
        const through = b.nodes.some(n => n.id !== e.from && n.id !== e.to && Math.abs((at[n.id][0] - x1) * dy - (at[n.id][1] - y1) * dx) / len < R && (at[n.id][0] - x1) * dx + (at[n.id][1] - y1) * dy > 0 && (at[n.id][0] - x2) * dx + (at[n.id][1] - y2) * dy < 0);
        const bend = through ? 46 + 34 * steps : has.has(e.to + "\n" + e.from) ? 30 : 0, side = through && dx < 0 ? 1 : 1, cx = (x1 + x2) / 2 + nx * bend * 1.6 * side, cy = (y1 + y2) / 2 + ny * bend * 1.6 * side;
        const edgeOf = (x, y, r) => { const a = Math.atan2(cy - y, cx - x), k = r > R ? Math.min(r / Math.max(.01, Math.abs(Math.cos(a))), R / Math.max(.01, Math.abs(Math.sin(a)))) : R; return [x + Math.cos(a) * k, y + Math.sin(a) * k]; };
        const [a, c] = edgeOf(x1, y1, rx(e.from)), [f, g] = edgeOf(x2, y2, rx(e.to));
        d = `M${a} ${c}Q${cx} ${cy} ${f} ${g}`; [lx, ly] = [(x1 + x2) / 2 + nx * (bend * .8 + 13), (y1 + y2) / 2 + ny * (bend * .8 + 13) + 5];
      }
      out.push(s("path", { d, class: cls, pathLength: 1, "marker-end": `url(#tip${hot ? "on" : ""})` })); if (e.label) { const t = s("text", { x: lx, y: ly, class: "elabel" + (fresh ? " new" : "") + (hot ? " on" : "") }); t.textContent = e.label; out.push(t); }
    }
    for (const n of b.nodes) {
      const [x, y] = at[n.id], r = rx(n.id), cls = "node" + (seen.has("n" + n.id) ? "" : " new") + (mark.has(n.id) || mark.has(n.label) ? " on" : "") + (n.accept ? " accept" : ""), shape = (k, c) => r > R ? s("rect", { x: x - r + k, y: y - R + k, width: 2 * (r - k), height: 2 * (R - k), rx: 16, class: c }) : s("circle", { cx: x, cy: y, r: R - k, class: c }), t = s("text", { x, y: y + 6 }); t.textContent = n.label;
      out.push(s("g", { class: cls }, shape(0, "body"), n.accept && shape(6, "inner"), t, n.start && s("path", { d: `M${x - r - 52} ${y}H${x - r - 3}`, class: "edge", "marker-end": "url(#tip)" })));
    }
    return svg(W, H, ...out);
  }
  function tree(root_, mark, seen) {
    const boxes = [], lines = []; let leaf = 0, deep = 0;
    (function put(n, d, path) {
      deep = Math.max(deep, d); const kids = n.children.map((c, i) => put(c, d + 1, path + "." + i)), x = kids.length ? (kids[0][0] + kids.at(-1)[0]) / 2 : 70 + leaf++ * 92, y = 50 + d * 92, w = Math.max(24, n.label.length * 5.5 + 14), key = "t" + path + n.label, fresh = seen.has(key) ? "" : " new";
      for (const [kx, ky] of kids) lines.push(s("path", { d: `M${x} ${y + 22}L${kx} ${ky - 24}`, class: "edge" + fresh, pathLength: 1 }));
      const t = s("text", { x, y: y + 6 }); t.textContent = n.label; boxes.push(s("g", { class: "node" + fresh + (mark.has(n.label) ? " on" : "") + (kids.length ? "" : " leaf") }, s("rect", { x: x - w, y: y - 22, width: 2 * w, height: 44, rx: 22, class: "body" }), t)); return [x, y];
    })(root_, 0, "r");
    return svg(Math.max(240, 48 + leaf * 92), 100 + deep * 92, ...lines, ...boxes);
  }
  const keys = b => b.type === "graph" ? [...(b.nodes || []).map(n => "n" + n.id), ...(b.edges || []).map(e => `e${e.from}\n${e.to}\n${e.label}`)] : b.type === "table" ? (b.rows || []).map((r, i) => i + r.join("\t")) : b.type === "lines" ? (b.lines || []).map(l => "l" + l) : (function all(n, p) { return n ? ["t" + p + n.label, ...n.children.flatMap((c, i) => all(c, p + "." + i))] : []; })(b.root, "r");
  function board(p, seen) {
    const b = p.board, mark = new Set(p.mark || []);
    if (b.type === "graph" && b.nodes?.length) return graph(b, mark, seen);
    if (b.type === "tree" && b.root) return tree(b.root, mark, seen);
    if (b.type === "table") return el("div", { className: "tablebox" }, el("table", {}, el("thead", {}, el("tr", {}, ...b.head.map(h => el("th", {}, h)))), el("tbody", {}, ...b.rows.map((r, i) => el("tr", { className: (seen.has(i + r.join("\t")) ? "" : "new ") + (mark.has(r[0]) ? "on" : "") }, ...r.map(c => el("td", {}, c)))))));
    return el("div", { className: "lines" + (p.kind === "showcase" ? " big" : "") }, ...(b.lines || []).map(l => el("p", { className: (seen.has("l" + l) ? "" : "new ") + (mark.has(l) ? "on" : "") }, l)));
  }
  function lesson(p) {
    const same = title === p.title + p.kind; if (!same) before = new Set(); title = p.title + p.kind;
    const bar = p.of ? el("div", { className: "dots", role: "img", ariaLabel: `Step ${p.n + 1} of ${p.of}` }, ...Array.from({ length: p.of }, (_, i) => el("i", { className: i === p.n ? "now" : i < p.n ? "past" : "" }))) : null;
    const input = el("input", { placeholder: p.kind === "showcase" ? "Ask me anything" : "Ask about this step", ariaLabel: "Your question", autocomplete: "off" }), typed = root.querySelector("form input")?.value || "", had = root.contains(document.activeElement) && document.activeElement.tagName === "INPUT";
    input.value = typed;
    const view = el("div", { className: "view" }, p.of ? board(p, before) : el("div", { className: "wait" }, el("i"), el("p", {}, "Drawing it up for you...")));
    root.replaceChildren(el("div", { className: "tophead" }, el("div", {}, el("small", {}, p.kind === "showcase" ? "Showcase" : "Whiteboard"), el("h1", {}, p.title)), bar, el("button", { type: "button", className: "icon", title: "Close", ariaLabel: "Close", onclick: () => say(p.kind === "showcase" ? "stop showcase" : "close the whiteboard") }, draw('<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>'))), view,
      el("div", { className: "foot" }, el("p", { className: "saying", role: "status" }, p.busy && p.of ? p.busy : p.said || p.say), p.of ? el("div", { className: "keys" }, el("button", { type: "button", disabled: p.n === 0, onclick: () => say("go back") }, "Back"), p.kind === "lesson" ? el("button", { type: "button", onclick: () => say("why") }, "Why?") : null,
        el("form", { onsubmit: e => { e.preventDefault(); const t = input.value.trim(); if (t) { input.value = ""; say(t); } } }, input), el("button", { type: "button", className: "next", disabled: p.n + 1 >= p.of, onclick: () => say("next") }, "Next")) : null));
    before = new Set(p.of ? keys(p.board) : []); if (had) input.focus();
    const box = root.querySelector(".tablebox"); if (box) box.scrollTop = box.scrollHeight;
  }

  // -- the countdown ----------------------------------------------------------
  function countdown(p) {
    const end = performance.now() + p.left * 1000, canvas = el("canvas", { ariaHidden: "true" }), clockBox = el("div", { className: "digits" }), line = el("p", { className: "until" }), sum = el("ul", { className: "recap" }); let alive = true, party = false, seconds = null;
    root.replaceChildren(canvas, el("div", { className: "middle" }, line, clockBox, sum), el("button", { type: "button", className: "icon leave", ariaLabel: "Close", title: "Close", onclick: () => say("close the countdown") }, draw('<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>')));
    const ctx = canvas.getContext("2d"), rockets = [], sparks = [], flashes = [], stars = Array.from({ length: 90 }, () => [Math.random(), Math.random() * .8, Math.random() * 1.4 + .3, Math.random() * 6]), colours = ["#a855f7", "#d8b4fe", "#f0abfc", "#fcd34d", "#7dd3fc", "#ffffff"];
    const burst = (x, y, big) => { const c = colours[Math.random() * colours.length | 0], d = colours[Math.random() * colours.length | 0], n = big ? 170 : 110, ringy = !big && Math.random() < .2; for (let i = 0; i < n; i++) { const a = (ringy ? i / n : Math.random()) * 6.283, v = (ringy ? 1 : .15 + .85 * Math.random() ** .7) * (big ? 6.5 : 4.5); sparks.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1, c: i % 3 ? c : d }); } flashes.push({ x, y, life: 1, c }); };
    let last = 0, launched = 0;
    function frame(t) {
      if (!alive) return; const left = end - performance.now(), slow = left > 11000 ? 90 : 0; // calm sky: a few pictures a second are enough
      if (!document.hidden && t - last >= slow) {
        const step = Math.min(3, (t - last) / 16.7) || 1; last = t; const w = canvas.width = innerWidth, h = canvas.height = innerHeight;
        for (const [x, y, r, a] of stars) { ctx.globalAlpha = .35 + .35 * Math.sin(t / 900 + a); ctx.fillStyle = "#e9d5ff"; ctx.beginPath(); ctx.arc(x * w, y * h, r, 0, 6.3); ctx.fill(); }
        const total = Math.max(0, Math.ceil(left / 1000));
        if (total !== seconds) { seconds = total; const d = total / 86400 | 0, hh = (total % 86400) / 3600 | 0, mm = (total % 3600) / 60 | 0, ss = total % 60, two = n => String(n).padStart(2, "0");
          if (total > 0) { line.textContent = total > 10 ? `until ${p.year}` : ""; clockBox.className = "digits" + (total <= 10 ? " final" : ""); clockBox.replaceChildren(el("b", {}, total <= 10 ? String(total) : (d ? d + "d " : "") + `${two(hh)}:${two(mm)}:${two(ss)}`)); }
          else if (!party) { party = t; line.textContent = "Happy New Year"; clockBox.className = "digits year"; clockBox.replaceChildren(el("b", {}, String(p.year))); sum.replaceChildren(...p.recap.map((r, i) => { const li = el("li", {}, r); li.style.animationDelay = `${1.5 + i * .9}s`; return li; })); for (let i = 0; i < 4; i++) burst(w * (.2 + .2 * i), h * (.2 + Math.random() * .25), true); } }
        if (party && t - party < 480000 && t - launched > (t - party < 20000 ? 330 : 900)) { launched = t; rockets.push({ x: w * (.12 + Math.random() * .76), y: h, vy: -(h / 62 + Math.random() * 4), to: h * (.12 + Math.random() * .35) }); }
        ctx.globalAlpha = 1; ctx.globalCompositeOperation = "lighter"; for (const f of flashes) { f.life -= .035 * step; if (f.life > 0) { const g = ctx.createRadialGradient(f.x, f.y, 0, f.x, f.y, 190); g.addColorStop(0, f.c); g.addColorStop(1, "transparent"); ctx.globalAlpha = f.life * .45; ctx.fillStyle = g; ctx.fillRect(f.x - 190, f.y - 190, 380, 380); } } ctx.globalAlpha = 1; for (const r of rockets) { r.y += r.vy * step; ctx.fillStyle = "#fde68a"; ctx.fillRect(r.x - 1, r.y, 2.5, 12); if (r.y < r.to) { r.gone = true; burst(r.x, r.y, Math.random() < .35); } }
        for (const q of sparks) { q.x += q.vx * step; q.y += q.vy * step; q.vx *= .982 ** step; q.vy = q.vy * .982 ** step + .045 * step; q.life -= .0115 * step; if (q.life > 0) { ctx.globalAlpha = q.life; ctx.strokeStyle = q.c; ctx.lineWidth = 2.8; ctx.lineCap = "round"; ctx.beginPath(); ctx.moveTo(q.x, q.y); ctx.lineTo(q.x - q.vx * 4.5, q.y - q.vy * 4.5); ctx.stroke(); } }
        for (const list of [rockets, sparks, flashes]) for (let i = list.length; i--;) if (list[i].gone || list[i].life <= 0) list.splice(i, 1);
      }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame); return () => { alive = false; };
  }

  async function load() {
    const mine = ++asked, p = await api("stage", {}, true); if (mine !== asked) return;
    if (!p || !p.kind) { document.body.dataset.stage = "off"; root.inert = true; if (stopSky) stopSky(); stopSky = null; shown = null; root.replaceChildren(); title = ""; return; }
    const kind = p.showcase ? "showcase" : p.kind; document.body.dataset.stage = kind; root.inert = false; root.dataset.kind = p.kind;
    if (p.kind === "countdown") { const id = `${p.year}${p.preview}${Math.round(p.at)}`; if (shown === id) return; if (stopSky) stopSky(); shown = id; stopSky = countdown(p); return; }
    if (stopSky) { stopSky(); stopSky = null; } shown = p.kind; lesson(p);
  }
  addEventListener("keydown", e => { if (document.body.dataset.stage === "off" || !shown || root.dataset.kind === "countdown" || e.target.tagName === "INPUT") return; if (e.key === "ArrowRight" || e.key === "PageDown") say("next"); else if (e.key === "ArrowLeft" || e.key === "PageUp") say("go back"); });
  return { load };
})();
