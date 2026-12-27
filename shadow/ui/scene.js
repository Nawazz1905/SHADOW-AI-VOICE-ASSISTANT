"use strict";
// The little violet world on top of the event calendar. Only transforms and opacity move, and everything stands still when nobody is there.
const Scene = (() => {
  const svg = (box, body, cls) => { const t = document.createElement("template"); t.innerHTML = `<svg viewBox="0 0 ${box}" preserveAspectRatio="${cls === "hills" || cls === "meadow" ? "none" : "xMidYMax meet"}" class="${cls}" aria-hidden="true">${body}</svg>`; return t.content.firstElementChild; };
  const some = (n, make) => Array.from({ length: n }, (_, i) => make(i));
  const put = (node, css) => { for (const [k, v] of Object.entries(css)) node.style.setProperty(k, v); return node; };
  const rand = (a, b) => a + Math.random() * (b - a);
  const dot = (c, x, y, r) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}"/>`;
  const NECKSIDE = '<g class="o o-scarf"><path d="M57 49c6 8 18 9 26 4l1 5c-9 6-23 5-30-4z" fill="#8b3ff0"/><path d="M58 53c-7 3-12 8-14 13l7 1 1 5c5-4 9-10 10-16z" fill="#7427dc"/></g><g class="o o-cape"><path d="M60 47C44 40 22 44 4 62c12-2 18 2 22 8 8-10 22-14 37-13z" fill="#c026d3"/><path d="M60 47C44 42 26 46 10 59c16-6 34-7 51-5z" fill="#e35bf0"/><circle cx="66" cy="54" r="4" fill="#ffd76a"/></g>';
  const NECKFRONT = '<g class="o o-scarf"><path d="M25 60c10 7 24 7 34 0l2 6c-11 8-27 8-38 0z" fill="#8b3ff0"/><path d="M48 66l9 3-3 11-6-3z" fill="#7427dc"/></g><g class="o o-cape"><path d="M24 60C14 70 8 84 9 95l12-6 4-19zM60 60c10 10 16 24 15 35l-12-6-4-19z" fill="#c026d3"/><path d="M24 60c11 8 25 8 36 0l1 5c-11 8-27 8-38 0z" fill="#e35bf0"/><circle cx="42" cy="68" r="4" fill="#ffd76a"/></g>';
  const TOPSIDE = `<g class="o o-flowers">${[[57, 24], [64, 20.5], [72, 20], [79, 23]].map(([x, y], i) => dot(["#f0abfc", "#c4b5fd", "#f9a8d4", "#a78bfa"][i], x, y, 4.2) + dot("#fff1c2", x, y, 1.6)).join("")}</g><g class="o o-headphones"><path d="M59 40C52 18 78 12 80 26" fill="none" stroke="#7c3aed" stroke-width="4" stroke-linecap="round"/><ellipse cx="61" cy="40" rx="6" ry="8" fill="#9d5cff"/><ellipse cx="61" cy="40" rx="3" ry="5" fill="#d8b4fe"/></g><g class="o o-glasses"><path d="M77 27l2.600 5.200 5.800.8-4.200 4 1 5.700-5.200-2.700-5.200 2.700 1-5.700-4.200-4 5.800-.8z" fill="#ffd76a" stroke="#c026d3" stroke-width="1.400"/><path d="M71 35L59 33" stroke="#c026d3" stroke-width="1.800"/></g><g class="o o-crown"><path d="M59 25l-1-13 7 6 5-9 5 9 7-6-1 13z" fill="#ffd76a"/><path d="M59 22h22v4H59z" fill="#f5b93c"/>${dot("#c026d3", 70, 18, 2)}</g><g class="o o-party"><path d="M61 24L73-4l9 26z" fill="#e35bf0"/><path d="M65 14l13-5M62.500 20l18-6" stroke="#fff" stroke-width="2"/>${dot("#ffd76a", 73, -5, 4)}</g>`;
  const TOPFRONT = `<g class="o o-flowers">${[[25, 30], [33, 25.5], [42, 24], [51, 25.5], [59, 30]].map(([x, y], i) => dot(["#f0abfc", "#c4b5fd", "#f9a8d4", "#a78bfa", "#f0abfc"][i], x, y, 4.6) + dot("#fff1c2", x, y, 1.8)).join("")}</g><g class="o o-headphones"><path d="M20 44C18 14 66 14 64 44" fill="none" stroke="#7c3aed" stroke-width="4.500" stroke-linecap="round"/><rect x="14" y="37" width="10" height="17" rx="5" fill="#9d5cff"/><rect x="60" y="37" width="10" height="17" rx="5" fill="#9d5cff"/></g><g class="o o-glasses">${[34, 50].map(x => `<path d="M${x} 34.500l2.700 5.500 6 .9-4.400 4.200 1 6-5.300-2.900-5.300 2.900 1-6-4.400-4.200 6-.9z" fill="#ffd76a" fill-opacity=".9" stroke="#c026d3" stroke-width="1.500"/>`).join("")}</g><g class="o o-crown"><path d="M27 28l-2-15 9 7 8-11 8 11 9-7-2 15z" fill="#ffd76a"/><path d="M27 25h30v4H27z" fill="#f5b93c"/>${dot("#c026d3", 42, 20, 2.4)}</g><g class="o o-party"><path d="M31 27L42-6l11 33z" fill="#e35bf0"/><path d="M36 14l13-4M33 22l18-6" stroke="#fff" stroke-width="2.200"/>${dot("#ffd76a", 42, -7, 4.5)}</g><g class="carrot"><path d="M37 60c-1-4 10-4 9 0l-4 16c-.6 1.600-1.400 1.600-2 0z" fill="#fb923c"/><path d="M39 65h4M39.500 69h3" stroke="#e0701a" stroke-width="1.200"/><path d="M41 58c-4-3-3-6-1-7 1 2 1 4 1 7zM42 58c3-3 4-5 2-7-2 2-2 4-2 7z" fill="#5fae8c"/></g>`;
  const SIDE = wearSide => `<g class="ears"><path d="M60 27C46 20 36 6 39 2c4-4 19 8 27 21z" fill="#efe6ff"/><path d="M59 23C50 17 43 9 43 6c4 0 13 8 19 15z" fill="#f3a8dc"/><path d="M66 24C58 12 56-1 61-2c6-1 11 12 12 24z" fill="#fff"/><path d="M67 20c-4-8-6-17-4-18 3 1 6 9 7 17z" fill="#f3a8dc"/></g><circle cx="13" cy="52" r="8.500" fill="#fff"/><g class="hind far"><ellipse cx="33" cy="71" rx="12" ry="5" fill="#cdbcf0"/></g><g class="fore far"><rect x="55" y="58" width="8" height="19" rx="4" fill="#cdbcf0"/></g><ellipse cx="41" cy="54" rx="27" ry="18.500" fill="#f4eeff"/><path d="M16 60c8 12 38 15 50 2-3 9-13 11-25 11s-23-5-25-13z" fill="#d9caf7"/><g class="hind"><circle cx="27" cy="59" r="13" fill="#fff"/><ellipse cx="29" cy="73" rx="13" ry="5" fill="#fff"/></g><g class="fore"><rect x="60" y="57" width="8.500" height="20" rx="4.200" fill="#fff"/></g><circle cx="71" cy="38" r="17" fill="#fff"/>${wearSide}<path class="shut" d="M73.500 35.500q3.500 3 7 0" fill="none" stroke="#2b124f" stroke-width="1.800" stroke-linecap="round"/><g class="lid"><circle cx="77" cy="35" r="3.200" fill="#2b124f"/><circle cx="78.200" cy="33.800" r="1.100" fill="#fff"/></g><ellipse cx="74" cy="43" rx="4" ry="2.400" fill="#f9a8d4" opacity=".8"/><path d="M86 38c2 0 3 1.500 1 2.700-1.500 1-3 0-3-1.200s1-1.500 2-1.500z" fill="#e879c4"/>${TOPSIDE}`;
  const FRONT = wearFront => `<g class="ears"><ellipse cx="30" cy="15" rx="7" ry="17" fill="#fff" transform="rotate(-9 30 28)"/><ellipse cx="30" cy="16" rx="3.400" ry="12" fill="#f3a8dc" transform="rotate(-9 30 28)"/><ellipse cx="54" cy="15" rx="7" ry="17" fill="#fff" transform="rotate(9 54 28)"/><ellipse cx="54" cy="16" rx="3.400" ry="12" fill="#f3a8dc" transform="rotate(9 54 28)"/></g><ellipse cx="42" cy="76" rx="20" ry="17" fill="#f4eeff"/><ellipse cx="42" cy="79" rx="11" ry="11" fill="#fff"/><ellipse cx="29" cy="91" rx="9" ry="5" fill="#fff"/><ellipse cx="55" cy="91" rx="9" ry="5" fill="#fff"/><g class="pawl"><ellipse cx="27" cy="74" rx="5.500" ry="10" fill="#fff" transform="rotate(18 27 74)"/></g><g class="pawr"><ellipse cx="59" cy="70" rx="5.500" ry="11" fill="#fff" transform="rotate(-24 57 74)"/></g>${wearFront}<circle cx="42" cy="44" r="22" fill="#fff"/><path class="shut" d="M30 43q4 3.500 8 0M46 43q4 3.500 8 0" fill="none" stroke="#2b124f" stroke-width="1.800" stroke-linecap="round"/><g class="lid"><circle cx="34" cy="43" r="3.300" fill="#2b124f"/><circle cx="35.200" cy="41.800" r="1.100" fill="#fff"/><circle cx="50" cy="43" r="3.300" fill="#2b124f"/><circle cx="51.200" cy="41.800" r="1.100" fill="#fff"/></g><ellipse cx="29" cy="50" rx="4" ry="2.400" fill="#f9a8d4" opacity=".85"/><ellipse cx="55" cy="50" rx="4" ry="2.400" fill="#f9a8d4" opacity=".85"/><path d="M42 47.500c2 0 2.600 1.300 1 2.300-.7.500-1.300.500-2 0-1.600-1-1-2.300 1-2.300z" fill="#e879c4"/><path d="M42 50.500c0 3-4.500 3.500-5 .7M42 50.500c0 3 4.500 3.500 5 .7" fill="none" stroke="#6b4a94" stroke-width="1.300" stroke-linecap="round"/>${TOPFRONT}`;
  const TINT = ["#f0abfc", "#c4b5fd", "#f9a8d4", "#a78bfa", "#e9d5ff"];
  const petals = (c, x, y, r) => some(5, i => `<circle cx="${x + Math.sin(i * 1.2566) * r}" cy="${y - Math.cos(i * 1.2566) * r}" r="${r * .82}" fill="${c}"/>`).join("") + `<circle cx="${x}" cy="${y}" r="${r * .62}" fill="#fff1c2"/>`;
  const flower = (i, open, cls) => svg("30 44", `<path d="M15 43C14 32 16 26 15 14" fill="none" stroke="#6fbf9b" stroke-width="2.200" stroke-linecap="round"/><path d="M15 34c-7 0-9-4-9-7 5 0 8 2 9 7zM15 30c6-1 8-4 8-7-5 0-7 2-8 7z" fill="#5fae8c"/>` + (open ? `<g class="bloom">${petals(TINT[i % 5], 15, 12, 6)}</g>` : `<path d="M15 5c5 4 5 9 0 12-5-3-5-8 0-12z" fill="${TINT[i % 5]}"/>`), cls);
  const house = (wall, roof) => svg("60 58", `<rect x="40" y="8" width="7" height="14" fill="#5b2f8f"/><path d="M4 28L30 6l26 22z" fill="${roof}"/><rect x="10" y="27" width="40" height="29" rx="2" fill="${wall}"/><path d="M25 56V42a5 5 0 0 1 10 0v14z" fill="#5b2f8f"/><path class="snow" d="M2 30L30 5l28 25c-4 2-5-2-8 0s-5-2-8 0-5-2-8 0-5-2-8 0-5-2-8 0-5-2-8 0-4 2-8 0z" fill="#fff"/><g class="lamp" fill="#ffe3a8"><rect x="14" y="33" width="8" height="8" rx="1.500"/><rect x="38" y="33" width="8" height="8" rx="1.500"/></g>`, "house");
  const tree = c => svg("40 60", `<rect x="17.500" y="38" width="5" height="21" rx="2" fill="#3d1d68"/><circle cx="20" cy="22" r="16" fill="${c}"/><circle cx="11" cy="31" r="10" fill="${c}"/><circle cx="29" cy="31" r="10" fill="${c}"/><circle cx="14" cy="17" r="4" fill="#fff" opacity=".14"/>`, "tree");
  const cloudy = () => svg("90 40", '<path d="M18 36a13 13 0 0 1 0-26 20 20 0 0 1 37-3 15 15 0 0 1 20 29z" fill="#fff" opacity=".82"/><path d="M18 36a13 13 0 0 1-12-8c14 6 52 7 78-3a15 15 0 0 1-9 11z" fill="#d9c4ff" opacity=".7"/>', "cloud");
  // Diwali moves with the moon.
  const DIWALI = ["2026-11-08", "2027-10-29", "2028-10-17", "2029-11-05", "2030-10-26"];
  const season = (now = new Date()) => { const m = now.getMonth() + 1; return DIWALI.some(d => { const n = (now - new Date(`${d}T12:00`)) / 864e5; return n > -4 && n < 2; }) ? "diwali" : m === 12 || m < 3 ? "winter" : m < 5 ? "spring" : m < 9 ? "summer" : "autumn"; };
  const LANTERN = '<path d="M20 2v6" stroke="#ffe3a8" stroke-width="1.500"/><path d="M12 8h16l5 12-5 14H12L7 20z" fill="#c026d3"/><path d="M16 11h8l3 9-3 11h-8l-3-11z" fill="#ffd76a"/><path d="M13 34h14v3H13zM16 37l-1 9M20 37v11M24 37l1 9" fill="#7c3aed" stroke="#e35bf0" stroke-width="1.300"/>';
  let kind = season(), who = { name: "", wear: "scarf", best: 0, outfits: [] }, party = "", finished = false, celebrated = "", held = 0, woken = 0;
  let node = null, bunny, bubble, timer = 0, x = 12, seenAt = Date.now(), lines = [], turn = 0;

  function make() {
    const box = (cls, ...kids) => el("div", { className: cls }, ...kids), night = new Date().getHours(), dark = night >= 18 || night < 6;
    bubble = box("bubble");
    bunny = el("button", { type: "button", className: "bunny", "aria-label": "Pet the bunny", }, box("shade"), box("hop", svg("100 80", SIDE(NECKSIDE), "side"), svg("84 98", FRONT(NECKFRONT), "front")), bubble);
    bunny.onpointerdown = e => { bunny.setPointerCapture(e.pointerId); held = setTimeout(cuddle, 380); };
    bunny.onpointerup = bunny.onpointercancel = () => { if (held === -1) { held = 0; later(900); } else if (held) { clearTimeout(held); held = 0; pet(); } };
    bunny.onclick = e => { if (!e.detail) pet(); };  // the keyboard
    node = box(`scene ${kind}${dark ? " dark" : ""}`,
      ...some(26, () => put(el("i", { className: "star" }), { left: `${rand(1, 99)}%`, top: `${rand(2, 46)}%`, "--s": `${rand(1.5, 3.4)}px`, "--d": `${rand(-5, 0)}s` })),
      box("orbit"), el("i", { className: "shoot" }),
      ...some(4, i => put(cloudy(), { top: `${[8, 26, 15, 34][i]}%`, "--w": `${[96, 62, 78, 50][i]}px`, "--t": `${[95, 130, 112, 150][i]}s`, "--d": `${[-20, -75, -88, -40][i]}s` })),
      svg("60 86", '<path d="M30 2c17 0 26 12 26 25 0 14-14 24-19 33H23C18 51 4 41 4 27 4 14 13 2 30 2z" fill="#c084fc"/><path d="M30 2c8 0 12 12 12 25 0 14-6 24-8 33h-8c-2-9-8-19-8-33C18 14 22 2 30 2z" fill="#f5d0fe"/><path d="M24 61l2 10M36 61l-2 10" stroke="#e9d5ff"/><rect x="23" y="71" width="14" height="11" rx="3" fill="#7c3aed"/>', "balloon"),
      ...some(3, i => put(svg("30 12", '<path d="M1 7c5-6 10-5 14 1 4-6 9-7 14-1" fill="none" stroke="#f5e9ff" stroke-width="2" stroke-linecap="round"/>', "bird"), { "--d": `${-i * 1.1}s`, top: `${19 + i * 5}%` })),
      svg("1200 200" , '<path d="M0 90Q150 20 320 78T640 60T960 74T1200 46V200H0z" fill="#6d35b8"/><path d="M0 120Q200 62 420 108T820 98T1200 88V200H0z" fill="#5a279f"/>', "hills"),
      box("lake", ...some(5, i => put(el("i"), { left: `${8 + i * 19}%`, top: `${20 + i * 31 % 60}%`, "--d": `${-i}s` })), svg("60 50", '<path d="M29 4v32H8z" fill="#fff"/><path d="M33 10v26h17z" fill="#e9d5ff"/><path d="M6 39h48l-7 9H13z" fill="#c026d3"/>', "boat"),
        svg("44 34", '<path d="M4 20c6 3 9 0 13-1 9-3 21 0 22 5 0 7-8 9-18 9S4 30 4 20z" fill="#ffe08a"/><circle cx="31" cy="12" r="9" fill="#ffe08a"/><path d="M39 12l5 2-5 3z" fill="#fb923c"/><circle cx="33" cy="10" r="1.700" fill="#2b124f"/><path d="M13 23c5 4 12 4 15 0" fill="none" stroke="#e8b949" stroke-width="2" stroke-linecap="round"/>', "duck")),
      svg("1200 120", '<path d="M0 34Q180-6 400 26T800 20T1200 30V120H0z" fill="#3f1a78"/><path d="M0 58Q260 24 560 52T1200 50V120H0z" fill="#34135f"/>', "meadow"),
      put(house("#efe2ff", "#a855f7"), { left: "31%", "--w": "46px", bottom: "33%" }), put(house("#fbe7f7", "#7c3aed"), { left: "76%", "--w": "56px", bottom: "31%" }),
      ...some(6, i => put(el("i", { className: "puff" }), { left: `calc(${i < 3 ? 31 : 76}% + ${i < 3 ? 32 : 39}px)`, bottom: i < 3 ? "53%" : "55%", "--d": `${-(i % 3) * 1.5}s` })),
      ...some(6, i => put(tree(["#8b5cf6", "#7c3aed", "#a855f7"][i % 3]), { left: `${[25, 38, 58, 70, 87, 94][i]}%`, "--w": `${[34, 26, 30, 38, 44, 32][i]}px`, bottom: `${[31, 34, 33, 31, 28, 30][i]}%`, "--d": `${-i}s` })),
      ...some(17, i => put(flower(i, i % 4 !== 3, "flower"), { left: `${2 + i * 5.9 + rand(-1.5, 1.5)}%`, bottom: `${rand(1, 19)}%`, "--w": `${rand(15, 25)}px`, "--d": `${rand(-4, 0)}s` })),
      ...some(12, () => put(el("i", { className: "fly" }), { left: `${rand(3, 97)}%`, bottom: `${rand(6, 42)}%`, "--d": `${rand(-8, 0)}s`, "--t": `${rand(6, 11)}s` })),
      ...some(3, i => put(box("flutter", svg("30 24", `<g class="wing"><path d="M15 12C9-2 0 2 3 9c1 4 7 5 12 3zM15 12c-6 1-10 6-7 9s7-2 7-9z" fill="${TINT[i]}"/></g><g class="wing"><path d="M15 12c6-14 15-10 12-3-1 4-7 5-12 3zM15 12c6 1 10 6 7 9s-7-2-7-9z" fill="${TINT[i]}"/></g><rect x="14.200" y="7" width="1.600" height="11" rx=".8" fill="#2b124f"/>`, "")), { left: `${[14, 47, 82][i]}%`, bottom: `${[26, 38, 34][i]}%`, "--d": `${-i * 4}s` })),
      ...(kind === "winter" ? some(34, i => put(el("i", { className: "flake" }), { left: `${rand(0, 100)}%`, "--s": `${rand(3, 7)}px`, "--t": `${rand(7, 14)}s`, "--d": `${rand(-14, 0)}s`, "--x": `${rand(-40, 60)}px` })) : []),
      ...(kind === "diwali" ? some(8, i => put(svg("40 50", LANTERN, "lantern"), { left: `${4 + i * 12.4}%`, top: `${[0, 9, 3, 12, 1, 8, 4, 10][i]}%`, "--d": `${-i * .7}s` })) : []),
      ...some(6, i => put(svg("30 60", `<path d="M15 34q-5 12 1 25" fill="none" stroke="#fff" stroke-opacity=".6"/><ellipse cx="15" cy="17" rx="13" ry="16" fill="${TINT[i % 5]}"/><path d="M12 33h6l-3-4z" fill="${TINT[i % 5]}"/><ellipse cx="10" cy="11" rx="3" ry="5" fill="#fff" opacity=".5"/>`, "party"), { left: `${[8, 17, 41, 63, 83, 93][i]}%`, "--d": `${-i * 1.3}s` })),
      bunny, box("scenetext"));
  }
  const drift = () => put(el("div", { className: "drift", "aria-hidden": "true" }, ...some(16, i => put(el("i", { className: i % 3 ? { winter: "flake", autumn: "leaf", summer: "spark", diwali: "spark" }[kind] || "petal" : "spark" }), { left: `${rand(0, 100)}%`, "--t": `${rand(14, 27)}s`, "--d": `${rand(-27, 0)}s`, "--x": `${rand(-120, 160)}px` }))), {});
  const pose = name => { bunny.className = `bunny ${name} wear-${party ? "party" : who.wear}`; };
  const late = () => { const h = new Date().getHours(); return (h >= 23 || h < 5) && Date.now() - woken > 20000; };
  const hearts = n => { const all = some(n, i => put(el("i", { className: "heart" }, "💜"), { "--x": `${rand(-34, 34)}px`, "--d": `${i * .09}s` })); bunny.append(...all); setTimeout(() => all.forEach(h => h.remove()), 1900); };
  const halt = () => { const at = getComputedStyle(bunny).transform; bunny.style.transitionDuration = "0ms"; bunny.style.transform = at; if (at !== "none") x = Math.max(3, Math.min(91, new DOMMatrix(at).m41 / node.clientWidth * 100)); };
  function cuddle() { held = -1; seenAt = woken = Date.now(); clearTimeout(timer); halt(); pose("sit pet"); const more = () => { if (held !== -1) return; seenAt = Date.now(); hearts(3); setTimeout(more, 750); }; more(); }
  function celebrate() {
    halt(); pose("sit joy"); say(true, party ? party : "Whole day done! 🎉");
    const all = some(46, i => put(el("i", { className: "confetti" }), { left: `${rand(4, 96)}%`, background: [...TINT, "#ffd76a"][i % 6], "--d": `${rand(0, .7)}s`, "--x": `${rand(-70, 70)}px` })); node.append(...all); setTimeout(() => all.forEach(c => c.remove()), 4200); later(2600);
  }
  function later(ms) { clearTimeout(timer); timer = setTimeout(live, ms); }
  function live() {
    if (!node || !node.isConnected || calm) { timer = 0; return; }
    const idle = document.hidden || Date.now() - seenAt > 180000;  // nobody is looking: save the battery
    $("board").classList.toggle("still", idle);
    if (idle) return later(4000);
    if (held === -1) return later(600);
    if (finished && celebrated !== new Date().toDateString()) { celebrated = new Date().toDateString(); try { localStorage.setItem("bunnyDone", celebrated); } catch { /* only for this time then */ } return celebrate(); }
    if (late()) { pose("sit sleep"); return later(5000); }
    const what = Math.random();
    if (what < .62 || turn === 0) {
      turn++; const to = Math.max(3, Math.min(91, x + (Math.random() < .5 ? -1 : 1) * rand(16, 52))), far = Math.abs(to - x) * node.clientWidth / 100, ms = far / rand(95, 170) * 1000, deep = rand(2, 15);
      if (far < 40) return later(200);
      bunny.style.setProperty("--face", to < x ? -1 : 1); bunny.style.transitionDuration = `${ms}ms`; pose("run"); x = to;
      bunny.style.transform = `translate(${to / 100 * node.clientWidth}px,${-deep / 100 * node.clientHeight}px) scale(${1.12 - deep / 55})`;
      return later(ms + 60);
    }
    pose(what < .7 ? "sit" : what < .82 ? "sit wave" : "sit nibble"); say(what < .82 && what >= .7); later(rand(2200, 4200));
  }
  function say(on = true, words = "") { if (!on || !words && !lines.length) return; bubble.textContent = words || lines[turn++ % lines.length]; bubble.classList.add("on"); setTimeout(() => bubble.classList.remove("on"), 3600); }
  function pet() { seenAt = woken = Date.now(); halt(); pose("sit joy"); say(); hearts(6); later(1900); }
  for (const e of ["pointermove", "keydown"]) addEventListener(e, () => { if (Date.now() - seenAt > 180000 && node) { seenAt = Date.now(); $("board").classList.remove("still"); } seenAt = Date.now(); }, { passive: true });
  return {
    flower, season, look: wear => svg("84 98", FRONT(NECKFRONT), `wear-${wear}`), bunny: () => svg("84 98", FRONT(NECKFRONT), "napper wear-scarf dozing"),
    node: () => { if (!node) make(); return node; },
    text: (...kids) => { Scene.node().lastElementChild.replaceChildren(...kids.filter(Boolean)); },
    start: (what, more) => {
      lines = what; who = more.bunny || who; party = more.party; finished = more.finished; try { celebrated = localStorage.getItem("bunnyDone") || celebrated; } catch { /* no storage */ }
      if (season() !== kind) { kind = season(); node.className = node.className.replace(/winter|spring|summer|autumn|diwali/, kind); }
      node.classList.toggle("birthday", Boolean(party)); bunny.setAttribute("aria-label", `Pet ${who.name || "the bunny"}`); bunny.className = bunny.className.replace(/ ?wear-\w+/, "") + ` wear-${party ? "party" : who.wear}`; if (!$("board").querySelector(".drift")) $("board").prepend(drift()); if (!timer) { seenAt = Date.now(); bunny.style.transform = `translate(${x / 100 * (node.clientWidth || 900)}px,-14px)`; pose("sit"); later(500); }
    },
    stop: () => { clearTimeout(timer); timer = 0; const d = $("board").querySelector(".drift"); if (d) d.remove(); },
    joy: () => { if (node && node.isConnected) pet(); },
  };
})();
