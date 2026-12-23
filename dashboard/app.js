"use strict";
const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const plural = (n, w) => `${Number(n).toLocaleString()} ${w}${n === 1 ? "" : "s"}`;
let cfg = null, st = null, page = "", visit = 0;

/* ---------- talking to Flow ---------- */
async function api(path, method = "GET", body) {
  const r = await fetch(path, { method, headers: { "X-Flow": "1", "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
const act = (name, body = {}) => api(`/api/do/${name}`, "POST", body);
async function save(patch, msg = "Saved") {
  try { cfg = await api("/api/config", "PUT", patch); toast(msg); return true; } catch (e) { toast(e.message, true); return false; }
}
function toast(msg, err) {
  const t = $("#toast"); t.textContent = msg; t.className = "toast show" + (err ? " err" : "");
  clearTimeout(t.timer); t.timer = setTimeout(() => { t.className = "toast"; }, err ? 4500 : 2200);
}
async function copy(text) { try { await navigator.clipboard.writeText(text); toast("Copied"); } catch { toast("Couldn't copy. Select the text and press Ctrl+C.", true); } }
function ask(title, text, yes) {
  const d = $("#ask"); $("h2", d).textContent = title; $("p", d).textContent = text; $("[value=yes]", d).textContent = yes; d.returnValue = "no"; d.showModal();
  return new Promise(ok => d.addEventListener("close", () => ok(d.returnValue === "yes"), { once: true }));
}
const keyName = k => ({ windows: "Win", ctrl: "Ctrl", alt: "Alt", shift: "Shift", space: "Space" }[k] || k.replace(/\b\w/g, c => c.toUpperCase()));
const keys = k => (k || "").split("+").map(p => `<kbd>${esc(keyName(p.trim()))}</kbd>`).join(" + ");
const time = iso => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
function dayName(iso) {
  const d = new Date(iso), days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5);
  return days === 0 ? "Today" : days === 1 ? "Yesterday" : d.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
}

const shortDay = iso => { const d = dayName(iso); return d === "Today" || d === "Yesterday" ? d : new Date(iso).toLocaleDateString([], { day: "numeric", month: "short" }); };

/* ---------- status, bottom left ---------- */
let offline = false;
function drawStatus() {
  const el = $("#status"); let dot = "on", title = "Ready", note = cfg?.mode === "accurate" ? "Accurate mode" : "Fast mode", btn = `<button class="btn sm" data-act="pause">Pause</button>`;
  if (offline) [dot, title, note, btn] = ["", "Flow is closed", "Open start.bat to bring it back", ""];
  else if (!st) return;
  else if (st.error) [dot, title, note, btn] = ["bad", "Not working", "See the Home page", ""];
  else if (st.paused) [dot, title, note, btn] = ["", "Paused", "The hotkey does nothing", `<button class="btn sm main" data-act="pause">Resume</button>`];
  else if (st.recording) [dot, title, btn] = ["rec", "Listening", ""];
  else if (!st.fast_ready) [dot, title, note, btn] = ["wait", "Getting ready", "Loading the speech engine", ""];
  else if (cfg?.mode === "accurate" && !st.accurate_ready) [dot, note] = ["wait", "Loading Accurate mode"];
  const html = `<div><span class="dot ${dot}"></span><b>${title}</b><br>${note}</div><div>${btn}</div>`;
  if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
}
async function poll() {
  const was = offline, learned = st?.learned;
  try { st = await api("/api/status"); offline = false; } catch { offline = true; }
  if (st && cfg && !offline) cfg.mode = st.mode;
  drawStatus();
  if ((was && !offline) || (page === "dictionary" && learned !== undefined && st.learned !== learned && !$("#main").contains(document.activeElement))) show(page);
  setTimeout(poll, document.hidden ? 8000 : 2500);
}

/* ---------- Home ---------- */
const MODES = [["fast", "Fast", "Quick messages take about a second. Longer ones take up to about 5 seconds."], ["accurate", "Accurate", "About 3 seconds per sentence, longer for long stories. Slightly fewer mistakes."]];
async function home() {
  const o = await api("/api/overview"); cfg = o.config; st = o.status; drawStatus();
  const s = o.stats, max = Math.max(1, ...s.days.map(d => d.words)), topApp = Math.max(1, ...s.apps.map(a => a.count));
  const saved = s.minutes_saved >= 90 ? `${(s.minutes_saved / 60).toFixed(1)} h` : `${Math.round(s.minutes_saved)} min`;
  const steps = [[localStorage.getItem("micOk"), "Check your microphone", "Takes 3 seconds.", `<a class="btn sm" href="#settings">Test it</a>`],
    [cfg.about_me, "Tell Flow the names you use", "Your name, college, friends. It spells them right from then on.", `<a class="btn sm" href="#dictionary">Add names</a>`],
    [s.all.count, "Say something", "Click the box below, hold the keys, talk, and let go.", ""]];
  return { html: `
    ${st.error ? `<div class="alert" role="alert"><b>Flow can't listen right now.</b> ${esc(st.error)}<br>Try another engine in <a href="#settings">Settings</a>.</div>` : ""}
    <div class="head"><div><h1 class="talk">Hold ${keys(cfg.hotkey)} and talk</h1><p>Works in any app. Let go and your words appear where you're typing. Tap the keys once to go hands-free.</p></div></div>
    ${cfg.setup_done ? "" : `<div class="panel setup"><div class="sechead"><h2>Get set up</h2><button class="btn quiet" data-act="setup">${steps.every(x => x[0]) ? "All done, hide this" : "Hide this"}</button></div><ol>
      ${steps.map(([ok, t, d, b]) => `<li class="${ok ? "done" : ""}"><span class="check">✓</span><div><h3>${t}${ok ? ` <span class="soft small">(done)</span>` : ""}</h3><p class="soft small">${d}</p></div>${ok ? "" : b}</li>`).join("")}</ol></div>`}
    <div class="try"><textarea id="try" aria-label="Try a dictation here" placeholder="Try it here. Click in this box, then hold the keys and talk."></textarea>
      <div class="row"><span class="soft small grow" id="trycount"></span><button class="btn quiet" data-act="copytry">Copy</button><button class="btn quiet" data-act="cleartry">Clear</button></div></div>
    <div class="modes" role="radiogroup" aria-label="Mode">${MODES.map(([m, t, d]) => `<button class="mode" role="radio" data-mode="${m}" aria-checked="${(cfg.mode || "fast") === m}"><b>${t}</b><span>${d}</span></button>`).join("")}</div>
    <section><h2>Your talking so far</h2><div class="panel nums">
      <div><b>${s.today.words.toLocaleString()}</b><span>words today</span></div><div><b>${s.all.words.toLocaleString()}</b><span>words in all</span></div>
      <div><b>${s.wpm || "–"}</b><span>words a minute</span></div><div><b>${saved}</b><span>saved over typing</span></div><div><b>${plural(s.streak, "day")}</b><span>in a row</span></div></div></section>
    <section class="two"><div class="panel"><h2>Words this week</h2><div class="chart" role="img" aria-label="${s.days.map(d => `${d.date}: ${d.words} words`).join(", ")}">
      ${s.days.map(d => `<div class="bar ${d.words ? "" : "zero"}" title="${plural(d.words, "word")}, ${plural(d.count, "dictation")}"><div class="plot"><i style="height:${Math.round(d.words / max * 100)}%"></i></div><b>${d.words || "0"}</b><span>${new Date(d.date + "T00:00").toLocaleDateString([], { weekday: "short" })}</span></div>`).join("")}</div></div>
      <div class="panel"><h2>Where you use it</h2>${s.apps.length ? `<div class="apps">${s.apps.map(a => `<div><span>${esc(a.app)}</span><span class="soft">${a.count}</span><i style="width:${a.count / topApp * 100}%"></i></div>`).join("")}</div>` : `<p class="soft small" style="margin-top:10px">Your most used apps show up here after your next dictation.</p>`}</div></section>
    <section><div class="sechead"><h2>Latest</h2><a href="#history">All history</a></div><div class="panel recent">${o.recent.filter(h => !h.failed).map(h => `<a href="#history"><span>${esc(h.text)}</span><span class="soft small">${shortDay(h.time)}, ${time(h.time)}</span></a>`).join("") || `<div class="empty">Nothing yet. Your dictations will be listed here.</div>`}</div></section>`,
    bind() { const t = $("#try"); t.value = sessionStorage.getItem("try") || ""; const n = () => { sessionStorage.setItem("try", t.value); const w = t.value.trim() ? t.value.trim().split(/\s+/).length : 0; $("#trycount").textContent = w ? plural(w, "word") : ""; }; t.oninput = n; n(); } };
}

/* ---------- History ---------- */
let hist = [], histLimit = 60, histQ = "";
async function historyPage() {
  histLimit = 60; histQ = ""; [hist, cfg] = await Promise.all([api(`/api/history?limit=${histLimit}`), api("/api/config")]);
  return { html: `<div class="head"><div><h1>History</h1><p>Flow wrote a word wrong? Click it and type the right one. <mark>Highlighted</mark> names were corrected for you.</p></div></div>
    <div class="bar-tools"><input type="search" id="q" aria-label="Search your dictations" placeholder="Search everything you've said"><button class="btn" data-act="export">Export</button><button class="btn" data-act="clearhist">Delete all</button></div><div id="hist"></div>`,
    bind() { let timer; $("#q").oninput = e => { clearTimeout(timer); timer = setTimeout(async () => { histQ = e.target.value; histLimit = 60; await loadHist(); }, 200); }; drawHist(); } };
}
async function loadHist() {
  const q = histQ; try { const got = await api(`/api/history?limit=${histLimit}&q=${encodeURIComponent(q)}`); if (q === histQ && $("#hist")) { hist = got; drawHist(); } } catch (e) { toast(e.message, true); }
}
const bare = w => w.toLowerCase().replace(/^[^\w']+|[^\w']+$/g, "");
function entry(h) {
  const info = [time(h.time), h.app && esc(h.app), `${Math.round(h.audio_s)} s of talking`, h.failed ? "" : `${h.proc_s} s wait`].filter(Boolean).join(" · ");
  if (h.failed) return `<article class="entry" data-id="${esc(h.id)}"><p class="text soft">Flow couldn't write this one down, but the recording is safe.</p><div class="meta"><span class="info">${info}</span>${h.has_audio ? `<button class="btn sm main" data-act="recheck">Try again</button><button class="btn quiet" data-act="play">Play</button>` : ""}<button class="btn quiet" data-act="del">Delete</button></div></article>`;
  const fixes = new Map((h.fixes || []).flatMap(([from, to]) => to.split(/\s+/).map(w => [bare(w), from])));
  const words = h.text.split(/(\s+)/).map(w => !w.trim() ? esc(w) : fixes.has(bare(w)) ? `<mark class="w" title="Heard “${esc(fixes.get(bare(w)))}”">${esc(w)}</mark>` : `<span class="w">${esc(w)}</span>`).join("");
  const changed = h.diff.some(d => d.op !== "same");
  return `<article class="entry" data-id="${esc(h.id)}"><div class="text">${words}</div>
    ${h.accurate ? `<div class="better"><div class="sechead"><h3>Accurate version</h3><button class="btn quiet" data-act="copyacc">Copy</button></div><div class="text">${esc(h.accurate)}</div></div>` : ""}
    <div class="heard hidden">${h.diff.map(d => d.op === "same" ? esc(d.w) : d.op === "del" ? `<del>${esc(d.w)}</del>` : `<ins>${esc(d.w)}</ins>`).join(" ")}</div>
    <div class="meta"><span class="info">${info}${h.mode === "accurate" ? ` · Accurate mode` : ""}</span><button class="btn quiet" data-act="copytext">Copy</button>${h.has_audio ? `<button class="btn quiet" data-act="play">Play</button>${h.accurate || h.mode === "accurate" ? "" : `<button class="btn quiet" data-act="recheck">Re-check</button>`}` : ""}${changed ? `<button class="btn quiet" data-act="heard">What it heard</button>` : ""}<button class="btn quiet" data-act="del">Delete</button></div></article>`;
}
function drawHist() {
  const groups = []; for (const h of hist) { const d = dayName(h.time); if (groups.at(-1)?.[0] !== d) groups.push([d, []]); groups.at(-1)[1].push(h); }
  $("#hist").innerHTML = groups.map(([d, rows]) => `<h2 class="day">${d}</h2><div class="panel">${rows.map(entry).join("")}</div>`).join("") + (hist.length >= histLimit ? `<p style="text-align:center;margin-top:20px"><button class="btn" data-act="more">Show older</button></p>` : "")
    || `<div class="panel empty">${histQ ? `Nothing matches “${esc(histQ)}”.` : cfg.save_history === false ? "History is turned off in Settings." : "Nothing here yet. Hold the keys and say something."}</div>`;
}
let player = null, playing = null;
function stopPlayer() { player?.pause(); if (playing) playing.textContent = "Play"; player = playing = null; }
function closePop() { $$(".pop").forEach(p => p.remove()); }
function fixPop(el) {
  closePop(); const sel = String(getSelection()).trim(), box = el.closest(".text");
  const wrong = (sel && box.textContent.includes(sel) ? sel : el.textContent).replace(/^[^\w']+|[^\w']+$/g, ""), r = el.getBoundingClientRect();
  const p = document.createElement("form"); p.className = "panel pop"; p.style.left = `${Math.max(8, Math.min(r.left, innerWidth - 326)) + scrollX}px`; p.style.top = `${r.bottom + 8 + scrollY}px`;
  p.innerHTML = `<label>Flow wrote<input type="text" name="wrong" value="${esc(wrong)}" required></label><label>It should be<input type="text" name="right" required autocomplete="off"></label><div class="row end"><button type="button" class="btn sm" data-act="closepop">Cancel</button><button class="btn sm main">Always fix this</button></div>`;
  document.body.append(p); p.right.focus();
  p.onsubmit = async e => { e.preventDefault(); const [w, rt] = [p.wrong.value.trim(), p.right.value.trim()]; if (!w || !rt) return; try { cfg = await api("/api/fix", "POST", { wrong: w, right: rt }); closePop(); toast(`From now on “${w}” becomes “${rt}”`); } catch (err) { toast(err.message, true); } };
}

/* ---------- Dictionary ---------- */
async function dictionary() {
  const [c, about] = await Promise.all([api("/api/config"), api("/api/about_terms")]); cfg = c;
  const fixes = [...Object.entries(cfg.learned || {}).map(([k, v]) => [k, v, "learned"]), ...Object.entries(cfg.replacements || {}).map(([k, v]) => [k, v, "replacements"])], snips = Object.entries(cfg.snippets || {});
  const line = ([k, v, from]) => `<div><span>${esc(k)}${from === "learned" ? ` <span class="tag hot">learned by itself</span>` : ""}</span><span class="to">${esc(v)}</span><button class="btn quiet" data-act="forget" data-from="${from}" data-key="${esc(k)}">Remove</button></div>`;
  return { html: `<div class="head"><div><h1>Dictionary</h1><p>When you correct a word Flow typed, it remembers. Anything here works from your next dictation.</p></div></div>
    <section style="margin-top:0"><h2>About you</h2><p>Write a few lines with the names you say often: yours, people, places, your college or company.</p><form class="panel pad" data-form="about"><textarea name="about" rows="4" maxlength="2000" aria-label="About you" placeholder="I'm Dilshad. I studied at SRM University in Chennai. My friends are Deepa, Soni and Riya.">${esc(cfg.about_me || "")}</textarea><div class="row" style="margin-top:11px"><span class="soft small grow">${about.terms.length ? `Flow listens for: ${about.terms.map(esc).join(", ")}` : "Start names with a capital letter so Flow can spot them."}</span><button class="btn main">Save</button></div></form></section>
    <section><h2>Fixes</h2><p>When Flow hears the words on the left, it writes the ones on the right.</p><div class="panel lines">${fixes.map(line).join("")}<div><form data-form="fix"><input type="text" name="k" aria-label="Flow hears" placeholder="Flow hears: canting" required><input type="text" name="v" aria-label="Flow writes" placeholder="Flow writes: canteen" required><button class="btn">Add</button></form></div></div></section>
    <section><h2>Snippets</h2><p>Say a short phrase and Flow types the whole thing: an address, an email, a sign-off.</p><div class="panel lines">${snips.map(([k, v]) => line([k, v, "snippets"])).join("")}<div><form data-form="snippet"><input type="text" name="k" aria-label="You say" placeholder="You say: my address" required><textarea name="v" rows="1" aria-label="Flow types" placeholder="Flow types: 12 Lake Road, Chennai" required></textarea><button class="btn">Add</button></form></div></div></section>
    <section><h2>Extra words</h2><p>Names and terms Flow should expect. A word that sounds alike gets swapped for these.</p><div class="panel pad">${(cfg.vocabulary || []).length ? `<div class="chips" style="margin-bottom:14px">${cfg.vocabulary.map(v => `<span class="chip">${esc(v)}<button data-act="unword" data-key="${esc(v)}" aria-label="Remove ${esc(v)}">✕</button></span>`).join("")}</div>` : ""}<form class="row" data-form="word"><input class="grow" type="text" name="v" aria-label="New word" placeholder="Priyanka" required style="width:auto"><button class="btn">Add</button></form></div></section>` };
}
const FORMS = {
  about: f => save({ about_me: f.about.value.trim() }, "Saved"),
  fix: f => save({ replacements: { ...cfg.replacements, [f.k.value.trim().toLowerCase()]: f.v.value.trim() } }, "Fix added"),
  snippet: f => save({ snippets: { ...cfg.snippets, [f.k.value.trim().toLowerCase()]: f.v.value } }, "Snippet added"),
  word: f => save({ vocabulary: [...new Set([...(cfg.vocabulary || []), f.v.value.trim()])] }, "Word added"),
};
document.addEventListener("submit", async e => {
  const name = e.target.dataset.form; if (!name) return; e.preventDefault();
  if (["k", "v"].some(n => e.target[n] && !e.target[n].value.trim())) return toast("Fill in both boxes", true);
  if (await FORMS[name](e.target)) { await show("dictionary", true); if (name !== "about") $(`[data-form=${name}] input`)?.focus(); }
});

/* ---------- Voice commands ---------- */
async function commands() {
  cfg = await api("/api/config");
  const list = rows => `<div class="panel lines cmds">${rows.map(([a, b]) => `<div><b>${a}</b><span class="soft">${b}</span></div>`).join("")}</div>`;
  return { html: `<div class="head"><div><h1>Voice commands</h1><p>Things you can say or press while you dictate.</p></div></div>
    <section style="margin-top:0"><h2>Keys</h2>${list([[`Hold ${keys(cfg.hotkey)}`, "Talk, then let go to write"], [`Tap ${keys(cfg.hotkey)}`, "Hands-free: keep talking, tap again to finish"], [keys("esc"), "Cancel. Nothing is written"]])}</section>
    <section><h2>Say it to lay out text</h2>${list([["“New line”", "Moves to the next line"], ["“New paragraph”", "Leaves an empty line"], ["“Bullet point”", "Starts a line with a dash"], ["“Press enter”", cfg.press_enter ? "At the very end: sends the message" : `Sends the message when you say it last. Turned off, <a href="#settings">turn it on in Settings</a>`]])}</section>
    <section><h2>Change your mind out loud</h2>${list([["“Meet Tuesday, no, Wednesday”", "Meet Wednesday"], ["“Send it to John, sorry, to Mike”", "Send it to Mike"], ["“Hi Bob. Scratch that. Hi Rob.”", "Hi Rob."], ["“Um, I I think, uh, yes”", "I think, yes"]])}</section>` };
}

/* ---------- Settings ---------- */
const HOTKEYS = ["ctrl+windows", "right ctrl", "ctrl+alt", "f8", "f9"];
const VERDICT = { good: ["good", "Sounds good. You're ready."], quiet: ["poor", "Very quiet. Move closer or raise the input volume in Windows sound settings."], loud: ["poor", "Too loud, it's distorting. Move back a little or lower the input volume."], silent: ["poor", "Flow heard almost nothing. If you were talking, pick another microphone or check it isn't muted."] };
const row = (title, text, control, cls = "") => `<div class="set ${cls}"><div><h3>${title}</h3><p>${text}</p></div>${control}</div>`;
const toggle = (k, title, text, on = cfg[k] !== false) => row(title, text, `<label class="switch"><input type="checkbox" data-tog="${k}" aria-label="${title}" ${on ? "checked" : ""}><i></i></label>`);
const options = (list, val) => list.map(([v, l]) => `<option value="${esc(v)}" ${v === val ? "selected" : ""}>${esc(l)}</option>`).join("");
async function settings() {
  [cfg, st] = await Promise.all([api("/api/config"), api("/api/status")]); const custom = !HOTKEYS.includes(cfg.hotkey), theme = localStorage.getItem("theme") || "";
  return { html: `<div class="head"><div><h1>Settings</h1><p>Changes apply right away.</p></div></div>
    <section style="margin-top:0"><h2>Talking</h2><div class="panel">
      ${row("Keys to hold", "Hold to talk, tap for hands-free.", `<select id="hotkey" aria-label="Keys to hold">${options([...HOTKEYS.map(k => [k, k.split("+").map(keyName).join(" + ")]), ["custom", "Something else…"]], custom ? "custom" : cfg.hotkey)}</select><input class="wide ${custom ? "" : "hidden"}" type="text" id="customkey" aria-label="Your own keys" value="${custom ? esc(cfg.hotkey) : ""}" placeholder="Type the keys, like ctrl+shift+space, then press Enter">`)}
      ${row("Microphone", "Which one Flow listens to.", `<select id="mic" data-cfg="microphone" aria-label="Microphone">${options([["", "Windows default"], ...(cfg.microphone ? [[cfg.microphone, cfg.microphone]] : [])], cfg.microphone)}</select>`)}
      ${row("Microphone test", "Press the button and talk normally for 3 seconds. Nothing is saved.", `<button class="btn" data-act="testmic" style="justify-self:end">Test microphone</button><div class="wide hidden" id="micout"><div class="meter"><i></i></div><p class="verdict"></p></div>`, "stack")}
      ${toggle("mic_ready", "Start listening instantly", "Keeps the microphone ready so your first word isn't cut off. Flow only hears you while you hold the keys.")}
    </div></section>
    <section><h2>Writing</h2><div class="panel">
      ${toggle("remove_fillers", "Tidy up what I say", "Removes um and uh, repeated words and false starts, and follows corrections like “Tuesday, no, Wednesday”.")}
      ${toggle("chat_style", "Casual in chats", "Leaves off the last full stop in WhatsApp, Slack, Discord, Telegram and Teams.")}
      ${toggle("press_enter", "Say “press enter” to send", "When it's the last thing you say, Flow presses Enter for you.")}
      ${toggle("restore_clipboard", "Keep what I copied", "Puts your copied text back after Flow pastes.")}
    </div></section>
    <section><h2>Learning</h2><div class="panel">
      ${toggle("learn_from_edits", "Learn from my corrections", "When you fix a word Flow typed, it remembers. Only that word is saved.")}
      ${toggle("use_screen_words", "Use names on my screen", "Spells names the way they appear in the app you're typing in. Screen text is never saved.")}
      ${toggle("auto_recheck", "Double-check long dictations", "In Fast mode, anything over 15 seconds is heard again by the Accurate model. The second version goes to History.")}
    </div></section>
    <section><h2>Look and sound</h2><div class="panel">
      ${row("Theme", "For this dashboard.", `<div class="seg" role="group" aria-label="Theme">${[["", "Auto"], ["light", "Light"], ["dark", "Dark"]].map(([v, l]) => `<button data-theme-pick="${v}" aria-pressed="${v === theme}">${l}</button>`).join("")}</div>`)}
      ${toggle("live_preview", "Show words while I talk", "In a box above the pill.")}
      ${toggle("idle_pill", "Show the pill when I'm not talking", "The small bar at the bottom of the screen.")}
      ${toggle("sound_cues", "Sounds", "A short beep when Flow starts and stops listening.")}
      ${row("Start with Windows", "Flow opens quietly in the background when you sign in.", `<label class="switch"><input type="checkbox" id="startup" aria-label="Start with Windows" ${st.startup ? "checked" : ""}><i></i></label>`)}
    </div></section>
    <section><h2>Privacy</h2><p>Your voice and text never leave this laptop.</p><div class="panel">
      ${toggle("save_history", "Save my history", "Turn off to keep nothing: no text, no recordings.")}
      ${row("Recordings to keep", "The newest ones, so you can play or re-check them. 0 keeps none.", `<input type="number" data-cfg="keep_recordings" min="0" max="5000" aria-label="Recordings to keep" value="${esc(cfg.keep_recordings)}">`)}
      ${row("Delete everything", "All dictations and recordings. Your dictionary stays.", `<button class="btn danger" data-act="clearhist" style="justify-self:end">Delete history</button>`)}
    </div></section>
    <section><h2>Speech engine</h2><p>What Fast mode runs on. Changing it takes a few seconds, longer the first time if it has to download.</p><div class="panel">
      ${row("Engine", "Parakeet made the fewest mistakes for its speed.", `<select data-cfg="engine" aria-label="Engine">${options([["parakeet", "Parakeet (recommended)"], ["whisper", "Whisper"]], cfg.engine)}</select>`)}
      ${cfg.engine === "whisper" ? row("Whisper size", "Bigger makes fewer mistakes but is slower.", `<select data-cfg="model" aria-label="Whisper size">${options([["tiny.en", "Tiny, fastest"], ["base.en", "Base"], ["small.en", "Small, most accurate"]], cfg.model)}</select>`)
        : row("Parakeet version", "Version 3 understood Indian English better.", `<select data-cfg="parakeet_model" aria-label="Parakeet version">${options([["nemo-parakeet-tdt-0.6b-v3", "Version 3 (recommended)"], ["nemo-parakeet-tdt-0.6b-v2", "Version 2, English only"]], cfg.parakeet_model)}</select>`)}
    </div></section>`,
    bind() { const mine = visit; act("mics").then(({ mics }) => { const sel = $("#mic"); if (!sel || mine !== visit) return; const all = [...new Set([...mics, cfg.microphone].filter(Boolean))]; sel.innerHTML = options([["", "Windows default"], ...all.map(m => [m, mics.includes(m) ? m : `${m} (not connected)`])], cfg.microphone); }).catch(() => {}); } };
}
async function setHotkey(v) { if (await save({ hotkey: v }, "Keys changed")) return true; toast(`Flow doesn't know the keys “${v}”`, true); return false; }
document.addEventListener("change", async e => {
  const t = e.target;
  if (t.dataset.tog) { if (!await save({ [t.dataset.tog]: t.checked })) t.checked = !t.checked; }
  else if (t.dataset.cfg) { const v = t.type === "number" ? Math.max(0, parseInt(t.value || "0", 10)) : t.value; if (await save({ [t.dataset.cfg]: v }) && t.dataset.cfg === "engine") show("settings", true); }
  else if (t.id === "hotkey") { $("#customkey").classList.toggle("hidden", t.value !== "custom"); if (t.value === "custom") $("#customkey").focus(); else setHotkey(t.value); }
  else if (t.id === "customkey" && t.value.trim()) setHotkey(t.value.trim().toLowerCase());
  else if (t.id === "startup") { try { const r = await act("startup", { on: t.checked }); t.checked = r.startup; toast(r.startup ? "Flow will start with Windows" : "Flow won't start by itself"); } catch (err) { t.checked = !t.checked; toast(err.message, true); } }
});

/* ---------- buttons ---------- */
const ACTS = {
  async pause() { const r = await act("pause", { on: !st.paused }); st.paused = r.paused; drawStatus(); },
  async setup() { if (await save({ setup_done: true }, "Hidden")) show("home", true); },
  copytry() { copy($("#try").value); }, cleartry() { const t = $("#try"); t.value = ""; t.oninput(); t.focus(); },
  copytext(b) { copy($(".text", b.closest(".entry")).textContent); }, copyacc(b) { copy($(".text", b.closest(".better")).textContent); },
  heard(b) { b.closest(".entry").querySelector(".heard").classList.toggle("hidden"); },
  play(b) { const mine = playing === b; stopPlayer(); if (mine) return; player = new Audio(`/audio/${encodeURIComponent(b.closest(".entry").dataset.id)}.wav`); playing = b; b.textContent = "Stop"; player.onended = stopPlayer; player.play().catch(() => { stopPlayer(); toast("Couldn't play that recording", true); }); },
  async recheck(b) { const label = b.textContent, id = b.closest(".entry").dataset.id; b.disabled = true; b.textContent = "Listening again…"; try { await api(`/api/recheck/${encodeURIComponent(id)}`, "POST"); toast("Done"); await loadHist(); } catch (e) { b.disabled = false; b.textContent = label; throw e; } },
  async del(b) { const id = b.closest(".entry").dataset.id; if (!await ask("Delete this dictation?", "The text and its recording will be gone for good.", "Delete")) return; await api(`/api/history/${encodeURIComponent(id)}`, "DELETE"); toast("Deleted"); loadHist(); },
  async clearhist() { if (!await ask("Delete your whole history?", "Every dictation and recording will be gone for good. Your dictionary and settings stay.", "Delete everything")) return; await api("/api/history", "DELETE"); toast("History deleted"); if (page === "history") loadHist(); },
  async export() { const r = await fetch("/api/export"), a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = "flow-history.txt"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); },
  more() { histLimit += 100; loadHist(); }, closepop: closePop,
  async forget(b) { const kept = { ...cfg[b.dataset.from] }; delete kept[b.dataset.key]; if (await save({ [b.dataset.from]: kept }, "Removed")) show("dictionary", true); },
  async unword(b) { if (await save({ vocabulary: cfg.vocabulary.filter(v => v !== b.dataset.key) }, "Removed")) show("dictionary", true); },
  async testmic(b) {
    const out = $("#micout"), bar = $("i", out), say = $(".verdict", out); out.classList.remove("hidden"); say.className = "verdict"; say.textContent = "Listening. Say anything."; b.disabled = true; let on = true;
    (async () => { while (on) { try { bar.style.width = `${Math.round((await api("/api/status")).level * 100)}%`; } catch { /* next one */ } await new Promise(r => setTimeout(r, 70)); } bar.style.width = "0"; })();
    try { const r = await act("test_mic"), [cls, text] = VERDICT[r.verdict]; say.classList.add(cls); say.textContent = (r.fell_back ? "That microphone isn't connected, so this was the Windows default. " : "") + text; if (r.verdict === "good") localStorage.setItem("micOk", "1"); }
    catch (e) { say.classList.add("poor"); say.textContent = `Couldn't use the microphone: ${e.message}`; } finally { on = false; b.disabled = false; }
  },
};
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-act]"), m = e.target.closest("[data-mode]"), th = e.target.closest("[data-theme-pick]");
  if (b) { try { await ACTS[b.dataset.act](b); } catch (err) { toast(err.message, true); } }
  else if (m) { if (m.getAttribute("aria-checked") !== "true" && await save({ mode: m.dataset.mode }, m.dataset.mode === "accurate" ? "Accurate mode is loading. Fast fills in until it's ready." : "Fast mode on")) { $$("[data-mode]").forEach(x => x.setAttribute("aria-checked", x === m)); drawStatus(); } }
  else if (th) { const v = th.dataset.themePick; if (v) { localStorage.setItem("theme", v); document.documentElement.dataset.theme = v; } else { localStorage.removeItem("theme"); delete document.documentElement.dataset.theme; } $$("[data-theme-pick]").forEach(x => x.setAttribute("aria-pressed", x === th)); }
  else if (e.target.classList.contains("w")) fixPop(e.target);
  else if (!e.target.closest(".pop")) closePop();
});
document.addEventListener("keydown", e => { if (e.key === "Escape") closePop(); });

/* ---------- pages ---------- */
const PAGES = { home, history: historyPage, dictionary, commands, settings };
async function show(p, quiet) {
  const me = ++visit, main = $("#main"); page = p; closePop(); stopPlayer();
  $$("[data-page]").forEach(a => { a.classList.toggle("on", a.dataset.page === p); a.dataset.page === p ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
  if (innerWidth <= 860) { const l = $(".links"), a = $(`[data-page=${p}]`); l.scrollLeft = a.offsetLeft - l.offsetLeft - 60; }
  document.title = p === "home" ? "Flow" : `${$(`[data-page=${p}]`).textContent} · Flow`;
  const wait = quiet ? 0 : setTimeout(() => { if (me === visit) main.innerHTML = `<div class="ghost" style="height:44px;width:55%;margin-bottom:26px"></div><div class="ghost" style="height:150px;margin-bottom:16px"></div><div class="ghost" style="height:230px"></div>`; }, 120);
  try { const v = await PAGES[p](); clearTimeout(wait); if (me !== visit) return; main.innerHTML = v.html; v.bind?.(); if (!quiet) scrollTo(0, 0); drawStatus(); }
  catch (e) { clearTimeout(wait); if (me === visit) main.innerHTML = `<div class="panel empty"><h2>Flow isn't answering</h2><p style="margin-top:6px">Open <b>start.bat</b> in the Flow folder. This page comes back by itself.<br><span class="small">${esc(e.message)}</span></p></div>`; }
}
const go = () => { const p = location.hash.slice(1); show(PAGES[p] ? p : "home"); };
addEventListener("hashchange", go); go(); poll();
