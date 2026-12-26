// Screens only. Every price, fill and balance comes from the database; nothing here works out money.
const $ = (s, el = document) => el.querySelector(s);
const view = $("#view");
const sb = supabase.createClient(SS.url, SS.key, { auth: { persistSession: true, autoRefreshToken: true } });
const money = (n, d = 2) => (n < 0 ? "-" : "") + "$" + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const cents = c => money(c / 100);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const cls = x => x > 0 ? "up" : x < 0 ? "down" : "dim";
const help = sec => `<a class="help" href="#/rules/${sec}" title="How this works">?</a>`;
// Initials in a circle, tinted by team (or by name for players), so lists scan at a glance.
const hue = s => [...String(s)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
const initials = n => String(n || "?").replace(/[^A-Za-z' -]/g, "").split(/[ -]+/).filter(Boolean).map(w => w[0]).slice(0, 2).join("").toUpperCase() || "?";
const av = (name, key, size = "") => `<span class="av ${size}" style="--h:${hue(key || name)}" aria-hidden="true">${esc(initials(name))}</span>`;
const LOGO = `<svg width="30" height="30" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12 6 8l3 3 5-6"/><path d="M10 5h4v4"/></svg>`;
const store = { get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} } };
let token = 0, pollTimer = null, user = null, league = null;   // league: the market row being viewed
const names = {};   // member id -> display name, per league

const rpc = async (fn, args) => { const { data, error } = await sb.rpc(fn, args); if (error) throw new Error(error.message); return data; };
const q = async req => { const { data, error } = await req; if (error) throw new Error(error.message); return data; };
const fail = e => `<div class="msg">${esc(e.message)}</div>`;
const day = iso => new Date(iso + (iso.length === 10 ? "T12:00:00" : "")).toLocaleDateString("en-US", { month: "short", day: "numeric" });
const easternToday = () => new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date());   // the database's day

// The athletes of every season the league trades (NFL, NBA, NHL), each tagged with its sport.
let athletes = null, athletesFor = "";
const leagueSeasons = () => (league && league.seasons && league.seasons.length ? league.seasons : [SS.season]);
const sportOf = sid => String(sid).split("-")[0].toUpperCase();
const offered = () => (SS.seasons && SS.seasons.length ? SS.seasons : [SS.season]);   // the sports a new league can trade
async function loadAthletes() {
  const ids = leagueSeasons(), key = ids.join(",");
  if (!athletes || athletesFor !== key) {
    const rows = await q(sb.from("athletes").select("id,season_id,ticker,name,team,pos,fair_value,index_group").in("season_id", ids).order("name"));
    athletes = rows.map(a => ({ ...a, sport: sportOf(a.season_id) })); athletesFor = key;
  }
  return athletes;
}
const byTicker = async t => (await loadAthletes()).find(a => a.ticker === t);
// Index units (INDEXES.md): an index is a row like an athlete's (ticker HOU.NFL), held as units priced at its NAV.
const isIndex = a => !!(a && a.index_group);
const label = a => isIndex(a) ? `${a.name} index` : a.name;
const KIND = { team: "Team", division: "Division", conference: "Conference" };
const unitWord = (a, n) => isIndex(a) ? (n === 1 ? "unit" : "units") : (n === 1 ? "share" : "shares");
// The database says the market maker is out "while <name> plays"; for an index, say why in plain words.
const plain = (a, e) => isIndex(a) && /market maker is out/.test(e.message)
  ? { message: `${a.ticker} is closed while ${a.sport} games are on. It opens again after the overnight update; a limit order can wait for it.` } : e;

async function loadLeague() {
  const mine = await q(sb.from("markets").select("*").order("created_at"));
  const id = store.get("league");
  league = mine.find(m => m.id === id) || mine[0] || null;
  $("#league").textContent = league ? league.name : "";
  $("#season").textContent = league ? leagueSeasons().map(sportOf).join(" · ") : SS.season;
  if (league) {
    store.set("league", league.id);
    const ms = await q(sb.from("members").select("id,display_name,joined_at").eq("market_id", league.id));
    ms.forEach(m => names[m.id] = m);
  }
  return mine;
}
// The universal market has no end date (stored as 31 Dec 9999) and no join code to share.
const isUniversal = m => m && m.kind === "universal";
const dates = m => isUniversal(m) ? `since ${day(m.starts_on)}, no end date` : `${day(m.starts_on)} to ${day(m.ends_on)}`;
const needLeague = () => `<div class="card">Join or create a league first. <a href="#/leagues">Leagues</a></div>`;

// ---- Sign in
function signin() {
  view.innerHTML = `<div class="auth"><div class="mark">${LOGO}</div><h1>Sports Stocks</h1>
    <p>Athletes are stocks. Their stats pay you dividends. Play money only.</p></div>
    <div class="card"><h2 style="margin-top:0">Sign in</h2>
    <p class="dim small">Enter your email. We'll email you a sign-in code.</p>
    <input type="email" id="em" placeholder="you@example.com" autocomplete="email" inputmode="email">
    <button class="go" id="send">Send code</button><div id="out"></div></div>`;
  $("#send").onclick = async () => {
    const email = $("#em").value.trim(); if (!email) return;
    $("#send").disabled = true;
    const { error } = await sb.auth.signInWithOtp({ email, options: { shouldCreateUser: true } });
    if (error) { $("#out").innerHTML = fail(error); $("#send").disabled = false; return; }
    view.innerHTML = `<div class="auth"><div class="mark">${LOGO}</div></div><div class="card"><h2 style="margin-top:0">Check your email</h2>
      <p class="dim small">We sent a code to ${esc(email)}.</p>
      <input type="text" id="code" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="6-digit code from the email">
      <button class="go" id="ok">Sign in</button><button class="link" id="back">Use a different email</button><div id="out"></div></div>`;
    $("#back").onclick = signin;
    $("#ok").onclick = async () => {
      $("#ok").disabled = true;
      const { data, error } = await sb.auth.verifyOtp({ email, token: $("#code").value.replace(/\D/g, ""), type: "email" });
      if (error) { $("#out").innerHTML = fail({ message: "That code didn't work. Check the numbers, or go back and send a new one." }); $("#ok").disabled = false; return; }
      user = data.user; location.hash = "#/market"; start();
    };
  };
}

// ---- Leagues
async function leagues() {
  const my = ++token;
  const [mine, uni] = await Promise.all([loadLeague(), rpc("universal_market", {}).catch(() => null)]); if (my !== token) return;
  const joinCode = new URLSearchParams(location.search).get("join") || "";
  const today = easternToday();
  const byCode = `<h2>Join with a code</h2>
    <div class="card"><input type="text" id="jc" placeholder="Code" maxlength="6" value="${esc(joinCode)}" style="text-transform:uppercase">
      <input type="text" id="jn" placeholder="Your display name" maxlength="24"><button class="go" id="join">Join</button></div>`;
  view.innerHTML = `
    <h2>Your leagues</h2>
    ${mine.map(m => `<div class="card"><b>${esc(m.name)}</b> ${league && m.id === league.id ? '<span class="dim small">(showing)</span>' : ""}
      <div class="dim small">${dates(m)}${isUniversal(m) ? " · everyone plays here" : ` · code <b>${m.join_code}</b>`}</div>
      <div class="bar"><button class="chip on" data-open="${m.id}">Open</button>
        ${m.created_by === user.id ? `<button class="chip" data-edit="${m.id}">Dates</button><button class="chip" data-code="${m.id}">New code</button>
        <button class="chip" data-share="${m.id}">Share link</button>` : ""}</div></div>`).join("") || `<p class="dim">No leagues yet.</p>`}
    <div id="out"></div>
    ${joinCode ? byCode : ""}
    ${uni && !uni.member ? `<h2>The universal market</h2>
    <div class="card"><b>${esc(uni.name)}</b>
      <p class="small" style="margin:6px 0">One market for everyone, alongside your leagues. You start with <b>${cents(uni.starting_cents)}</b>,
        so you hold fewer shares and build up from dividends and good trades. It never ends.
        <span class="dim">${uni.players} player${uni.players === 1 ? "" : "s"} so far.</span></p>
      <input type="text" id="un" placeholder="Your display name" maxlength="24"><button class="go" id="ujoin">Join the universal market</button></div>` : ""}
    ${joinCode ? "" : byCode}
    <h2>Create a league</h2>
    <div class="card"><input type="text" id="cn" placeholder="League name" maxlength="40">
      <input type="text" id="cd" placeholder="Your display name" maxlength="24">
      <label class="dim small">Starts</label><input type="date" id="cs" value="${today}" min="${today}">
      <label class="dim small">Ends</label><input type="date" id="ce">
      ${offered().length > 1 ? `<div class="small">Sports: ${offered().map(sid => `<label><input type="checkbox" class="cseason" value="${esc(sid)}" checked> ${sportOf(sid)}</label>`).join(" ")}</div>` : ""}
      <button class="go" id="create">Create</button></div>
    <p><button class="link" id="so">Sign out (${esc(user.email)})</button></p>`;
  const leagues2 = async msg => { await leagues(); if (msg) $("#out").innerHTML = `<div class="msg ok">${esc(msg)}</div>`; };
  const run = async (fn, ok) => { try { await fn(); await leagues2(ok); } catch (e) { $("#out").innerHTML = fail(e); } };
  view.onclick = async e => {
    const d = e.target.dataset;
    if (d.open) { store.set("league", d.open); await loadLeague(); location.hash = "#/market"; }
    if (d.code) run(async () => { await rpc("new_join_code", { p_market: d.code }); }, "New code made.");
    if (d.share) { const m = mine.find(x => x.id === d.share); const url = `${location.origin}${location.pathname}?join=${m.join_code}`;
      try { await navigator.clipboard.writeText(url); $("#out").innerHTML = `<div class="msg ok">Link copied: ${esc(url)}</div>`; } catch (_) { $("#out").innerHTML = `<div class="notice">${esc(url)}</div>`; } }
    if (d.edit) {
      const m = mine.find(x => x.id === d.edit); const s = prompt("Start date (YYYY-MM-DD)", m.starts_on); if (!s) return;
      const en = prompt("End date (YYYY-MM-DD)", m.ends_on); if (!en) return;
      run(() => rpc("update_league", { p_market: m.id, p_name: m.name, p_starts_on: s, p_ends_on: en }), "Dates changed.");
    }
  };
  if ($("#ujoin")) $("#ujoin").onclick = () => run(async () => { const r = await rpc("join_universal", { p_display_name: $("#un").value }); store.set("league", r.market_id); }, "You're in the universal market.");
  $("#join").onclick = () => run(async () => { const r = await rpc("join_league", { p_code: $("#jc").value, p_display_name: $("#jn").value }); store.set("league", r.market_id); history.replaceState(null, "", location.pathname + "#/leagues"); }, "Joined.");
  $("#create").onclick = () => run(async () => {
    const base = { p_name: $("#cn").value, p_starts_on: $("#cs").value, p_ends_on: $("#ce").value, p_display_name: $("#cd").value };
    // Several sports: create_league(name, seasons[], ...) from db/migrations/010; one sport: the original call.
    const picked = offered().length > 1 ? [...document.querySelectorAll(".cseason:checked")].map(x => x.value) : offered();
    if (!picked.length) throw new Error("Choose at least one sport.");
    const r = await rpc("create_league", picked.length > 1 ? { ...base, p_seasons: picked } : { ...base, p_season: picked[0] });
    store.set("league", r.market_id); }, "League created.");
  $("#so").onclick = async () => { await sb.auth.signOut(); user = null; league = null; location.hash = "#/signin"; route(); };
}

// ---- Market
async function market() {
  const my = ++token;
  await loadLeague(); if (my !== token) return; if (!league) { view.innerHTML = needLeague(); return; }
  const [list, acct, rows] = await Promise.all([loadAthletes(), rpc("my_account", { p_market: league.id }), rpc("market_list", { p_market: league.id })]);
  if (my !== token) return;
  const mine = Object.fromEntries(acct.holdings.map(h => [h.athlete_id, h.shares]));
  const quote = Object.fromEntries(rows.map(r => [r.athlete_id, r]));
  const price = c => c == null ? "none" : cents(c);
  const quoted = a => { const r = quote[a.id]; return r ? `<span class="sub">Bid <b>${price(r.best_bid_cents)}</b> · Offer <b>${price(r.best_ask_cents)}</b> · Last <b>${price(r.last_cents)}</b>${r.mm_out ? " · market maker out" : ""}</span>` : ""; };
  // Sport chips appear only when the league trades more than one sport; each sport has its own position chips.
  const sports = SPORTS.filter(s => list.some(a => a.sport === s));
  const st = market.state ||= { sport: "All", pos: "All", q: "", kind: "athletes" };
  const people = list.filter(a => !isIndex(a));
  if (sports.length === 1) st.sport = sports[0];   // a one-sport league: no sport chips, its positions straight away
  else if (st.sport !== "All" && !sports.includes(st.sport)) { st.sport = "All"; st.pos = "All"; }
  const chips = (id, opts, on, key) => `<div class="bar" id="${id}">${opts.map(([v, label]) =>
    `<button class="chip ${v === on ? "on" : ""}" data-${key}="${v}">${label}</button>`).join("")}</div>`;
  const count = s => people.filter(a => a.sport === s).length;
  const hasIndexes = list.some(isIndex);
  view.innerHTML = `
    ${hasIndexes ? chips("kind", [["athletes", "Athletes"], ["indexes", "Indexes"]], st.kind, "k") : ""}
    <div class="bar"><input type="search" id="q" placeholder="Search name, team or ticker" value="${esc(st.q)}"></div>
    ${sports.length > 1 ? chips("sport", [["All", "All sports"], ...sports.map(s => [s, `${s} <span class="dim">${count(s)}</span>`])], st.sport, "s") : ""}
    <div id="posbar"></div>
    <div id="list"></div>`;
  const drawPos = () => {
    if (st.kind === "indexes") { $("#posbar").innerHTML = ""; return; }
    const pos = st.sport === "All" ? [] : POSITIONS[st.sport];
    if (!pos.includes(st.pos) && st.pos !== "Mine") st.pos = "All";
    $("#posbar").innerHTML = chips("pos", [["All", "All"], ...pos.map(p => [p, POS_LABEL[st.sport][p] || p]), ["Mine", "Mine"]], st.pos, "p");
    $("#pos").onclick = e => { const b = e.target.closest("[data-p]"); if (!b) return; st.pos = b.dataset.p; drawPos(); draw(); };
  };
  const draw = () => {
    const s = st.q.toLowerCase();
    if (st.kind === "indexes") return drawIndexes(s).catch(e => { $("#list").innerHTML = fail(e); });
    const shown = people.filter(a => (st.sport === "All" || a.sport === st.sport) &&
      (st.pos === "All" || (st.pos === "Mine" ? mine[a.id] : a.pos === st.pos)) &&
      (!s || (a.name + " " + a.team + " " + a.ticker).toLowerCase().includes(s))).sort((a, b) => b.fair_value - a.fair_value);
    $("#list").innerHTML = (shown.length ? `<p class="dim small count">${shown.length} athlete${shown.length === 1 ? "" : "s"}</p>` : "") +
      (shown.length ? `<div class="card" style="padding:4px 14px">` + shown.map(a => `
      <a class="row" href="#/athlete/${a.ticker}">${av(a.name, a.team)}<span class="t">${esc(a.name)}</span>
        <span class="num px">${money(a.fair_value)}</span>
        <span class="meta">${sports.length > 1 ? a.sport + " · " : ""}${a.ticker} · ${a.team} · ${a.pos}${mine[a.id] ? ` <span class="pill hold">You hold ${mine[a.id]}</span>` : ""}</span>
        <span class="pxl">fair value</span>${quoted(a)}</a>`).join("") + `</div>` : `<p class="dim">No athletes match.</p>`);
  };
  let ix = null;   // index_list, read once the Indexes view is opened
  const drawIndexes = async s => {
    if (!ix) { $("#list").innerHTML = `<p class="dim small">Loading…</p>`; ix = await rpc("index_list", { p_market: league.id }); if (my !== token) return; }
    const shown = ix.filter(x => (st.sport === "All" || x.sport === st.sport) && (!s || (x.name + " " + x.ticker).toLowerCase().includes(s)));
    const row = x => { const a = list.find(y => y.id === x.athlete_id) || {}; const r = quote[x.athlete_id];
      const ch = x.prev_nav ? x.nav / x.prev_nav - 1 : 0;
      return `<a class="row" href="#/athlete/${x.ticker}">${av(x.name, x.ticker)}<span class="t">${esc(x.name)} index</span>
        <span class="num px">${money(x.nav)}</span>
        <span class="meta">${sports.length > 1 ? x.sport + " · " : ""}${x.ticker} · ${x.members} member${x.members === 1 ? "" : "s"}${x.prev_nav ? ` · <span class="${cls(ch)}">${pct(ch)}</span>` : ""}${mine[x.athlete_id] ? ` <span class="pill hold">You hold ${mine[x.athlete_id]}</span>` : ""}${x.closed ? ` <span class="pill">closed: ${x.sport} games on</span>` : ""}</span>
        <span class="pxl">a unit (NAV)</span>${r && a.id ? quoted(a) : ""}</a>`; };
    const part = (kind, title) => { const xs = shown.filter(x => x.kind === kind); return xs.length ? `<h2>${title}</h2><div class="card" style="padding:4px 14px">${xs.map(row).join("")}</div>` : ""; };
    $("#list").innerHTML = (shown.length ? `<p class="dim small count">A unit holds every listed athlete in the group, weighted by fair value, with no athlete above 25% of it. It pays their dividends and trades only between games. ${help("indexes")}</p>` : `<p class="dim">No indexes match.</p>`) +
      part("conference", "Conferences") + part("division", "Divisions") + part("team", "Teams");
  };
  $("#q").oninput = e => { st.q = e.target.value; draw(); };
  if ($("#kind")) $("#kind").onclick = e => { const b = e.target.closest("[data-k]"); if (!b) return; st.kind = b.dataset.k;
    [...$("#kind").children].forEach(x => x.classList.toggle("on", x.dataset.k === st.kind)); drawPos(); draw(); };
  if ($("#sport")) $("#sport").onclick = e => { const b = e.target.closest("[data-s]"); if (!b) return; st.sport = b.dataset.s;
    if (st.pos !== "Mine") st.pos = "All";
    [...$("#sport").children].forEach(x => x.classList.toggle("on", x.dataset.s === st.sport)); drawPos(); draw(); };
  drawPos(); draw();
}

const SPORTS = ["NFL", "NBA", "NHL"];
const POSITIONS = { NFL: ["QB", "RB", "WR", "TE"], NBA: ["G", "F", "C"], NHL: ["C", "LW", "RW", "D", "G"] };
const POS_LABEL = { NFL: {}, NBA: { G: "Guards", F: "Forwards", C: "Centers" },
  NHL: { C: "Centers", LW: "Left wings", RW: "Right wings", D: "Defense", G: "Goalies" } };

// ---- History charts: inline SVG drawn to the card's width, coloured with the page's own tokens
const svgNS = 'xmlns="http://www.w3.org/2000/svg"';
const pct = x => (x > 0 ? "+" : "") + (x * 100).toFixed(1) + "%";
// Draw now, and again whenever the card's width changes (first layout, rotating a phone).
function fit(el, draw) {
  let w = -1;
  const go = () => { const now = Math.round(el.clientWidth); if (now && now !== w) { w = now; draw(); } };
  go(); if (window.ResizeObserver) new ResizeObserver(go).observe(el);
  if (!w) draw();
}
function chartBox(el) { return { w: Math.max(260, Math.round(el.clientWidth)), h: 170, l: 46, r: 10, t: 12, b: 22 }; }
function yTicks(lo, hi, fmt, B, y) {
  return [lo, (lo + hi) / 2, hi].map(v => `<line x1="${B.l}" x2="${B.w - B.r}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)" stroke-dasharray="2 4"/>
    <text x="${B.l - 6}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="var(--dim)">${fmt(v)}</text>`).join("");
}
// A line chart's stroke and the soft fill under it, green when it ends higher than it started and red when lower.
let gradN = 0;
function trendLine(path, x0, x1, base, rising) {
  const id = "g" + (++gradN), c = rising ? "var(--up)" : "var(--down)";
  return `<defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${c}" stop-opacity=".28"/><stop offset="1" stop-color="${c}" stop-opacity="0"/></linearGradient></defs>
    <path d="${path}L${x1.toFixed(1)},${base}L${x0.toFixed(1)},${base}Z" fill="url(#${id})"/>
    <path d="${path}" fill="none" stroke="${c}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>`;
}
// Hover or touch anywhere on the plot: a guide line jumps to the nearest point and the readout names it.
function bindHover(svg, xs, show, guide) {
  const pick = e => {
    const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) * (svg.viewBox.baseVal.width / r.width);
    let best = 0; xs.forEach((v, i) => { if (Math.abs(v - x) < Math.abs(xs[best] - x)) best = i; });
    if (guide) { guide.setAttribute("x1", xs[best]); guide.setAttribute("x2", xs[best]); guide.style.display = ""; }
    show(best);
  };
  svg.addEventListener("pointermove", pick); svg.addEventListener("pointerdown", pick);
  svg.addEventListener("pointerleave", () => { if (guide) guide.style.display = "none"; show(xs.length - 1); });
}

// Fair value by day (line) with this league's trades (dots), one dollar axis.
function priceChart(el, readout, vals, trades) {
  const B = chartBox(el);
  const pts = vals.map(v => ({ t: new Date(v.day + "T12:00:00").getTime(), v: v.fair_value, day: v.day }));
  const tds = trades.map(t => ({ t: new Date(t.at).getTime(), v: t.cents / t.shares / 100, n: t.shares }));
  const all = pts.concat(tds), t0 = Math.min(...all.map(p => p.t)), t1 = Math.max(...all.map(p => p.t));
  let lo = Math.min(...all.map(p => p.v)), hi = Math.max(...all.map(p => p.v));
  const pad = (hi - lo) * 0.08 || Math.max(hi * 0.05, 0.5); lo = Math.max(0, lo - pad); hi += pad;
  const x = t => B.l + (t1 === t0 ? 0.5 : (t - t0) / (t1 - t0)) * (B.w - B.l - B.r);
  const y = v => B.t + (1 - (v - lo) / (hi - lo)) * (B.h - B.t - B.b);
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join("");
  el.innerHTML = `<svg ${svgNS} viewBox="0 0 ${B.w} ${B.h}" width="100%" height="${B.h}" style="display:block;touch-action:pan-y" role="img" aria-label="Fair value by day">
    ${yTicks(lo, hi, v => money(v), B, y)}
    <text x="${B.l}" y="${B.h - 5}" font-size="11" fill="var(--dim)">${day(new Date(t0).toISOString().slice(0, 10))}</text>
    <text x="${B.w - B.r}" y="${B.h - 5}" font-size="11" fill="var(--dim)" text-anchor="end">${day(new Date(t1).toISOString().slice(0, 10))}</text>
    ${pts.length > 1 ? trendLine(line, x(pts[0].t), x(pts[pts.length - 1].t), B.h - B.b, pts[pts.length - 1].v >= pts[0].v) : ""}
    ${tds.map(p => `<circle cx="${x(p.t).toFixed(1)}" cy="${y(p.v).toFixed(1)}" r="4" fill="var(--accent)" stroke="var(--card)" stroke-width="2" opacity=".9"/>`).join("")}
    ${pts.length === 1 ? `<circle cx="${x(pts[0].t)}" cy="${y(pts[0].v)}" r="4" fill="var(--up)"/>` : ""}
    <line class="guide" y1="${B.t}" y2="${B.h - B.b}" stroke="var(--dim)" stroke-dasharray="3 3" style="display:none"/>
    <circle class="spot" r="5.5" fill="var(--ink)" stroke="var(--card)" stroke-width="2.5" style="display:none"/></svg>`;
  if (!pts.length) return;
  const svg = el.firstElementChild, spot = svg.querySelector(".spot"), xs = pts.map(p => x(p.t));
  const show = i => {
    const p = pts[i], prev = pts[i - 1];
    spot.setAttribute("cx", xs[i]); spot.setAttribute("cy", y(p.v)); spot.style.display = "";
    readout.innerHTML = `${day(p.day)}: fair value <b>${money(p.v)}</b>${prev ? ` <span class="${cls(p.v - prev.v)}">${pct(p.v / prev.v - 1)} on the day</span>` : ""}`;
  };
  bindHover(svg, xs, show, svg.querySelector(".guide")); show(pts.length - 1);
}

// Dividend paid per share in each game, oldest on the left.
function dividendChart(el, readout, games) {
  const B = chartBox(el); B.h = 130;
  const hi = Math.max(...games.map(g => g.per_share), 0.001) * 1.1;
  const n = games.length, slot = (B.w - B.l - B.r) / n, bw = Math.max(2, Math.min(28, slot - 2));
  const y = v => B.t + (1 - v / hi) * (B.h - B.t - B.b), base = y(0);
  const cx = i => B.l + slot * (i + 0.5);
  // Bars rise from the baseline with only the top corners rounded.
  const bar = (g, i) => { const x0 = cx(i) - bw / 2, top = y(g.per_share), r = Math.min(4, bw / 2, base - top);
    return `<path class="b" d="M${x0},${base}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x0 + bw - r}Q${x0 + bw},${top} ${x0 + bw},${top + r}V${base}Z" fill="var(--accent)"/>`; };
  el.innerHTML = `<svg ${svgNS} viewBox="0 0 ${B.w} ${B.h}" width="100%" height="${B.h}" style="display:block;touch-action:pan-y" role="img" aria-label="Dividend per share by game">
    ${yTicks(0, hi, v => "$" + v.toFixed(v < 1 ? 3 : 2), B, y)}
    ${games.map(bar).join("")}
    <text x="${cx(0)}" y="${B.h - 5}" font-size="11" fill="var(--dim)" text-anchor="${n > 1 ? "start" : "middle"}">Wk ${games[0].week}</text>
    ${n > 1 ? `<text x="${cx(n - 1)}" y="${B.h - 5}" font-size="11" fill="var(--dim)" text-anchor="end">Wk ${games[n - 1].week}</text>` : ""}</svg>`;
  const svg = el.firstElementChild, bars = [...svg.querySelectorAll(".b")];
  const show = i => { const g = games[i];
    bars.forEach((b, j) => b.style.opacity = j === i ? 1 : 0.45);
    readout.innerHTML = g.unit ? `Wk ${g.week} ${esc(g.opp)} (${day(g.day)}): <b>${money(g.per_share, 3)}</b> a unit` :
      `Wk ${g.week} ${esc(g.opp)} (${day(g.day)}): <b>${money(g.per_share, 3)}</b> a share from ${g.points.toFixed(2)} pts`; };
  bindHover(svg, games.map((_, i) => cx(i)), show); show(n - 1);
}

// Price and dividend history for one athlete, with plain-words summaries above each chart.
async function loadHistory(a, my) {
  const [vals, pays, trades, acct] = await Promise.all([
    q(sb.from("fair_values").select("day,fair_value").eq("athlete_id", a.id).order("day")),
    q(sb.from("payouts").select("game_id,points,per_share,record_time").eq("athlete_id", a.id).order("record_time")),
    q(sb.from("trades").select("at,shares,cents").eq("market_id", league.id).eq("athlete_id", a.id).order("at", { ascending: false }).limit(300)),
    rpc("my_account", { p_market: league.id })]);
  const gs = pays.length ? await q(sb.from("games").select("id,week,day,home,away").in("id", pays.map(p => p.game_id))) : [];
  const mine = pays.length ? await q(sb.from("dividends").select("game_id,shares,cents").eq("market_id", league.id).eq("athlete_id", a.id).eq("member_id", acct.member_id)) : [];
  if (my !== token) return;
  const gBy = Object.fromEntries(gs.map(g => [g.id, g])), myBy = Object.fromEntries(mine.map(d => [d.game_id, d]));
  const games = pays.map(p => { const g = gBy[p.game_id] || {};
    const opp = g.home === a.team ? "vs " + g.away : g.away === a.team ? "@ " + g.home : `${g.away || "?"} @ ${g.home || "?"}`;
    return { ...p, week: g.week ?? "?", day: g.day || p.record_time.slice(0, 10), opp, my: myBy[p.game_id], unit: isIndex(a) }; })
    .sort((x, y) => (x.day < y.day ? -1 : x.day > y.day ? 1 : 0));

  // Price
  const pr = $("#ph"), first = vals[0], last = vals[vals.length - 1];
  if (!vals.length && !trades.length) pr.innerHTML = `<span class="dim">No price history yet. It starts after the first overnight update.</span>`;
  else {
    const wk = vals.filter(v => v.day <= new Date(Date.now() - 7 * 864e5).toISOString().slice(0, 10)).pop();
    const lastTrade = trades[0], prev = vals[vals.length - 2];
    if (prev && $("#hchg")) $("#hchg").innerHTML = `<span class="pill ${cls(last.fair_value - prev.fair_value)}">${last.fair_value >= prev.fair_value ? "▲" : "▼"} ${money(Math.abs(last.fair_value - prev.fair_value))} (${pct(last.fair_value / prev.fair_value - 1)})</span><span class="dim small">since ${day(prev.day)}</span>`;
    pr.innerHTML = `<div id="phc"></div><div id="phr" class="small" style="min-height:20px"></div>
      <div class="kv small" style="margin-top:10px">
        ${first ? `<span>Fair value, ${day(first.day)} → now</span><span class="num">${money(first.fair_value)} → <b>${money(last.fair_value)}</b>
          <span class="${cls(last.fair_value - first.fair_value)}">${pct(last.fair_value / first.fair_value - 1)}</span></span>` : ""}
        ${wk && wk !== last ? `<span>Last 7 days</span><span class="num ${cls(last.fair_value - wk.fair_value)}">${pct(last.fair_value / wk.fair_value - 1)}</span>` : ""}
        ${vals.length ? `<span>Range</span><span class="num">${money(Math.min(...vals.map(v => v.fair_value)))} to ${money(Math.max(...vals.map(v => v.fair_value)))}</span>` : ""}
        <span>Trades in this league</span><span class="num">${trades.length}${trades.length === 300 ? "+" : ""}${lastTrade ? ` · last ${cents(lastTrade.cents / lastTrade.shares)}` : ""}</span></div>
      <div class="dim small" style="margin-top:8px">${isIndex(a) ? help("indexes") + "Line: a unit's value (NAV) after each update" : help("prices") + "Line: fair value each day"} &nbsp; <span style="color:var(--accent)">●</span> a trade in this league (price per ${isIndex(a) ? "unit" : "share"})</div>`;
    const asc = trades.slice().reverse();
    fit($("#phc"), () => priceChart($("#phc"), $("#phr"), vals, asc));
  }

  // Dividends
  const dv = $("#dh");
  if (!games.length) { dv.innerHTML = `<span class="dim">No dividends yet. They're paid the morning after each game.</span>`; return; }
  const tot = games.reduce((s, g) => s + g.per_share, 0), recent = games.slice(-3), best = games.reduce((b, g) => g.per_share > b.per_share ? g : b);
  const myTot = mine.reduce((s, d) => s + d.cents, 0);
  dv.innerHTML = `<div class="kv small">
      <span>Paid per ${isIndex(a) ? "unit" : "share"} this season</span><span class="num"><b>${money(tot, 3)}</b> over ${games.length} game${games.length > 1 ? "s" : ""}</span>
      <span>Average a game</span><span class="num">${money(tot / games.length, 3)}${games.length > 3 ? ` · last 3: ${money(recent.reduce((s, g) => s + g.per_share, 0) / 3, 3)}` : ""}</span>
      <span>Best game</span><span class="num">${money(best.per_share, 3)} (wk ${best.week} ${esc(best.opp)})</span>
      ${first ? `<span>Paid back of the ${day(first.day)} price</span><span class="num">${pct(tot / first.fair_value).replace("+", "")}</span>` : ""}
      ${myTot ? `<span>You've been paid here</span><span class="num up">${cents(myTot)}</span>` : ""}</div>
    <div id="dhc" style="margin-top:8px"></div><div id="dhr" class="small" style="min-height:20px"></div>
    <details style="margin-top:6px"><summary class="small dim">Every game</summary>
      <table><tr><th>Wk</th><th>Game</th>${isIndex(a) ? "" : `<th class="num">Pts</th>`}<th class="num">Per ${isIndex(a) ? "unit" : "share"}</th><th class="num">You got</th></tr>
      ${games.slice().reverse().map(g => `<tr><td>${g.week}</td><td>${esc(g.opp)}</td>${isIndex(a) ? "" : `<td class="num">${g.points.toFixed(2)}</td>`}<td class="num">${money(g.per_share, 3)}</td>
        <td class="num">${g.my ? `${cents(g.my.cents)} <span class="dim small">(${g.my.shares})</span>` : "–"}</td></tr>`).join("")}</table></details>`;
  fit($("#dhc"), () => dividendChart($("#dhc"), $("#dhr"), games));
}

// ---- Next 7 days: projected dividend and how the price would move, from the same formula as the overnight update.
// Fair value = expected points per team game x games/weeks x rate / weekly yield, so the expected dividend for one
// game is fair value x yield x weeks / games. After each game the expectation blends in what he scored:
// new = (old x (K + n) + points) / (K + n + 1), n = his team's games so far, K = the blend lever (4). Scoring exactly
// the projection leaves the price where it is; the weekly group re-check can still move it a little.
const seasonRows = {};   // season id -> its row (rate and levers), read once
async function loadOutlook(a, my) {
  const sid = a.season_id || SS.season;
  seasonRows[sid] ||= (await q(sb.from("seasons").select("id,sport,rate,economy").eq("id", sid)))[0];
  const seasonRow = seasonRows[sid];
  const [gs, acct] = await Promise.all([
    q(sb.from("games").select("id,week,kickoff,home,away,status,processed_at,playoff").eq("season_id", sid).or(`home.eq.${a.team},away.eq.${a.team}`).order("kickoff")),
    rpc("my_account", { p_market: league.id })]);
  if (my !== token) return;
  const el = $("#ol"), S = seasonRow, E = S && S.economy, sp = E && E.sports && E.sports[S.sport];
  if (!sp || !E.live) { el.innerHTML = `<span class="dim small">No projection for this season.</span>`; return; }
  const off = g => /POSTPONED|CANCEL/i.test(g.status || "");
  const now = Date.now(), soon = now + 7 * 864e5;
  const played = gs.filter(g => g.processed_at && !off(g)).length;   // his team's games so far (NBA/NHL: several a week)
  const next = gs.filter(g => !g.processed_at && !off(g) && new Date(g.kickoff).getTime() >= now - 6 * 36e5 && new Date(g.kickoff).getTime() < soon);
  const fv = a.fair_value, K = E.live.blend_games, perGame = fv * E.weekly_yield * sp.weeks / sp.games;
  const ptg = perGame / S.rate, held = (acct.holdings.find(h => h.athlete_id === a.id) || {}).shares || 0;
  const vs = g => g.home === a.team ? "vs " + g.away : "@ " + g.home;
  const when = g => new Date(g.kickoff).toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit" });
  if (!next.length) {
    el.innerHTML = `<div class="small"><b>No game in the next 7 days.</b> No dividend, and his price only moves with the weekly group re-check.</div>`;
    return;
  }
  const m = next.length, div = next.reduce((t, g) => t + perGame * (g.playoff ? E.live.playoff_boost : 1), 0);
  const after = pts => fv * (ptg * (K + played) + pts) / (ptg * (K + played + m));
  const zero = after(0), dbl = after(2 * ptg * m), perPt = fv / (ptg * (K + played + m));
  const box = (label, price, sub) => `<div><span class="dim">${label}</span><b class="${cls(price - fv)}">${money(price)}</b><span class="${cls(price - fv)}">${pct(price / fv - 1)}</span>${sub ? `<div class="dim">${sub}</div>` : ""}</div>`;
  el.innerHTML = `<div class="small">${next.map(g => `${vs(g)} · ${when(g)}${g.playoff ? " · playoff" : ""}`).join("<br>")}</div>
    <div class="kv small" style="margin-top:8px">
      <span>Projected dividend</span><span class="num"><b>${money(div, 3)}</b> a share <span class="dim">(${pct(div / fv).replace("+", "")} of price)</span></span>
      <span>Projected points</span><span class="num">${(ptg * m).toFixed(1)}${m > 1 ? ` over ${m} games` : ""}</span>
      ${held ? `<span>On your ${held} shares</span><span class="num up">≈ ${money(div * held)}</span>` : ""}
      <span>Each point above or below</span><span class="num">${money(perPt)} on his price</span></div>
    <div class="outlook">${box("Scores 0 / sits out", zero)}${box(`Scores ${(ptg * m).toFixed(1)}`, fv, "his projection")}${box(`Scores ${(2 * ptg * m).toFixed(1)}`, dbl, "double")}</div>
    <div class="dim small" style="margin-top:6px">Fair value after the game${m > 1 ? "s" : ""}, if nothing else changes. Buying and selling move the market maker's price around it. ${help("prices")}</div>`;
}

// ---- What one unit of an index holds now: each member's shares per unit and their value (equal at the last update)
async function loadMembers(a, my) {
  const last = (await q(sb.from("index_updates").select("seq,day,members").eq("index_id", a.id).order("seq", { ascending: false }).limit(1)))[0];
  const ws = last ? await q(sb.from("index_weights").select("athlete_id,shares_per_unit").eq("index_id", a.id).eq("seq", last.seq)) : [];
  const list = await loadAthletes(); if (my !== token) return;
  const by = Object.fromEntries(list.map(x => [x.id, x]));
  const rows = ws.map(w => ({ ...w, a: by[w.athlete_id] || { name: w.athlete_id, ticker: "?", team: "", fair_value: 0 } }))
    .map(r => ({ ...r, value: r.shares_per_unit * r.a.fair_value })).sort((x, y) => y.value - x.value);
  const total = rows.reduce((t, r) => t + r.value, 0) || a.fair_value;
  $("#ol").innerHTML = rows.length ? `<table><tr><th>Athlete</th><th class="num">Shares a unit</th><th class="num">Value</th><th class="num">Weight</th></tr>
    ${rows.map(r => `<tr><td><div class="who">${av(r.a.name, r.a.team, "sm")}<div><a href="#/athlete/${r.a.ticker}">${esc(r.a.name)}</a><div class="dim small">${r.a.ticker} · ${esc(r.a.team)}</div></div></div></td>
      <td class="num">${r.shares_per_unit.toFixed(4)}</td><td class="num">${money(r.value)}</td><td class="num dim">${(r.value / total * 100).toFixed(1)}%</td></tr>`).join("")}</table>
    <div class="dim small" style="margin-top:6px">${rows.length} member${rows.length === 1 ? "" : "s"}${last.day ? `, set by the ${day(last.day)} update` : ", set when the index was listed"}. Each member counts in proportion to his fair value, and nobody is more than 25% of a unit (a star's extra goes to the rest). Weights are set again at each overnight update; athletes who change teams move index then.</div>`
    : `<span class="dim small">No members right now: the unit keeps its last value until athletes join.</span>`;
}

// ---- Athlete: book, order box, history, my open orders, recent trades
async function athlete(ticker, start) {
  const my = ++token;
  await loadLeague(); if (my !== token) return; if (!league) { view.innerHTML = needLeague(); return; }
  const a = await byTicker(ticker); if (my !== token) return; if (!a) { view.innerHTML = `<a class="back" href="#/market">‹ Market</a><div class="msg">No such athlete.</div>`; return; }
  let side = start === "sell" ? "sell" : "buy", kind = "market", seq = 0, preview = null, own = null, ordersSeen = null;
  const ix = isIndex(a), u = ix ? "unit" : "share";
  if (ix && market.state) market.state.kind = "indexes";   // back to the Market lands on the Indexes list
  view.innerHTML = `
    <a class="back" href="#/market">‹ Market</a>
    <div class="hero"><div class="top">${av(a.name, ix ? a.ticker : a.team, "lg")}<div><div class="tick">${ix ? `${a.ticker} · ${a.sport} · ${KIND[a.pos] || ""} index` : `${a.ticker} · ${a.team} · ${a.pos}`}</div><h1>${esc(label(a))}</h1></div></div>
      <div class="big">${money(a.fair_value)}</div><div class="chg"><span class="label">${ix ? "A unit's value (NAV)" : "Fair value"}</span><span id="hchg"></span></div></div>
    <div class="card" id="trade">
      <div id="own" class="own small"><span class="dim">Checking what you own…</span></div>
      <div class="seg"><button class="chip ${side === "buy" ? "on" : ""}" data-s="buy">Buy</button><button class="chip ${side === "sell" ? "on" : ""}" data-s="sell">Sell</button></div>
      <div class="seg"><button class="chip on" data-k="market">Now (market)</button><button class="chip" data-k="limit">My price (limit)</button></div>
      <div id="how" class="small dim"></div>
      <div class="bar"><input type="number" id="n" min="1" step="1" inputmode="numeric" placeholder="How many ${u}s?" style="flex:1;min-width:0">
        <input type="number" id="lp" min="0.01" step="0.01" inputmode="decimal" placeholder="Your price $ a ${u}" style="flex:1;min-width:0;display:none">
        <button class="chip" id="all" style="display:none">Sell all</button></div>
      <div id="pv" class="kv small" style="min-height:60px"></div><div id="out"></div>
      <button class="go ${side}" id="go" disabled>${side === "buy" ? "Buy" : "Sell"}</button>
      <div id="mm" class="small dim" style="margin-top:12px"></div><div id="last" class="small dim"></div></div>
    ${ix ? `<div class="card small" id="ixnote">One unit holds every listed ${esc(a.name)} athlete, weighted by fair value so the stars count more, but no athlete is more than 25% of it. The weights are set again each morning.
      It pays their dividends to whoever holds units at each game's kickoff. Units trade only between games: every ${a.sport} index closes at the first
      kickoff of the day and opens again after the overnight update. ${help("indexes")}</div>` : ""}
    <div class="card" id="ph"><span class="dim small">Loading…</span></div>
    <h2>Order book ${help("trading")}</h2><div class="card"><div id="book" class="book small"></div></div>
    ${ix ? `<h2>What a unit holds ${help("indexes")}</h2>` : `<h2>Next 7 days ${help("dividends")}</h2>`}<div class="card" id="ol"><span class="dim small">Loading…</span></div>
    <h2>Dividends ${help("dividends")}</h2><div class="card" id="dh"><span class="dim small">Loading…</span></div>
    <h2>Your open orders here</h2><div class="card" id="mine"></div>
    <h2>Recent trades</h2><div class="card" id="trades"></div>`;
  const n = $("#n"), lp = $("#lp"), go = $("#go"), pv = $("#pv"), out = $("#out"), all = $("#all");
  const verb = () => side === "buy" ? "Buy" : "Sell";
  // The lines around the order boxes: what this kind of order does, and what to type next. Wording only.
  const idle = () => {
    go.textContent = verb();
    pv.innerHTML = `<span class="dim hint">${side === "sell" && own && !own.free ? `You have no ${u}s of ${a.ticker} free to sell.` :
      `Type how many ${u}s${kind === "limit" ? " and your price" : ""} to see the total. Nothing happens until you press the ${verb()} button.`}</span>`;
  };
  const explain = () => {
    $("#how").textContent = kind === "market" ?
      (side === "buy" ? "Buys right away. You see the total cost first." : "Sells right away. You see what you'd get first, and the money goes into your cash.") :
      (side === "buy" ? "Name the most you'll pay. If nobody sells that low yet, your order waits and the cash is set aside. Cancel any time." :
        `Name the least you'll take. If nobody pays that much yet, your order waits and those ${u}s are set aside. Cancel any time.`);
    all.style.display = side === "sell" && own && own.free > 0 ? "" : "none";
    if (own) all.textContent = `Sell all ${own.free}`;
  };
  // What you own here and what you can spend, as the database reports it.
  const loadOwn = async () => {
    const acct = await rpc("my_account", { p_market: league.id }); if (my !== token) return;
    const h = acct.holdings.find(x => x.athlete_id === a.id) || {}, held = h.shares || 0, aside = h.set_aside || 0;
    own = { held, free: held - aside };
    $("#own").innerHTML = `<div><span class="dim">You own</span><b>${held} ${unitWord(a, held)}</b>${aside ? `<span class="dim">${aside} waiting to sell</span>` : ""}</div>
      <div><span class="dim">Cash to spend</span><b>${cents(acct.free_cents)}</b></div>`;
    explain(); if (!n.value) idle();
  };
  const loadBook = async () => {
    const b = await rpc("order_book", { p_market: league.id, p_athlete: a.id }); if (my !== token) return;
    const most = Math.max(1, ...b.bids.map(l => l.shares), ...b.asks.map(l => l.shares));
    const lines = (arr, c) => arr.map(l => `<div class="lvl ${c}" style="--w:${Math.round(l.shares / most * 100)}%"><span>${cents(l.price)}</span><span class="sh">× ${l.shares}</span>${l.asleep > 0 ? `<span class="zz dim">${l.asleep} asleep</span>` : ""}</div>`).join("") || `<div class="dim" style="padding:6px 8px">none</div>`;
    $("#book").innerHTML = `<div><div class="label">Bids (buyers)</div>${lines(b.bids, "bid")}</div><div><div class="label">Offers (sellers)</div>${lines(b.asks, "ask")}</div>`;
    const m = b.market_maker;
    $("#mm").innerHTML = m.out ? (ix ? `Market maker: <b>closed while ${a.sport} games are on</b>. Opens after the overnight update at the new NAV.` : `Market maker: <b>out while his team plays</b>. Fair value ${money(m.fair_value)}.`) :
      `Market maker (the game's own trader): the next ${u} costs <b>${cents(m.sells_from_cents)}</b> to buy${m.buys_from_cents != null ? ` and pays <b>${cents(m.buys_from_cents)}</b> to sell` : "; it has none to buy back yet"}.`;
    $("#last").textContent = b.last ? `Last trade ${cents(b.last.price_cents)} (${b.last.shares} sh)` : "No trades here yet.";
  };
  const loadMine = async () => {
    const os = (await q(sb.from("orders").select("*").eq("market_id", league.id).eq("athlete_id", a.id).eq("status", "open").order("placed_at", { ascending: false }))); if (my !== token) return;
    $("#mine").innerHTML = os.map(o => `<div class="kv small"><span>${o.side === "buy" ? "Buy" : "Sell"} ${o.remaining}${ix ? " " + unitWord(a, o.remaining) : ""} at ${cents(o.limit_cents)}</span><button class="chip small" data-c="${o.id}">Cancel</button></div>`).join("") || `<span class="dim">None.</span>`;
    const sig = os.map(o => `${o.id}:${o.remaining}`).join();   // an order placed, filled or cancelled changes what you own
    if (ordersSeen !== null && sig !== ordersSeen) loadOwn().catch(() => {});
    ordersSeen = sig;
  };
  const loadTrades = async () => {
    const ts = await q(sb.from("trades").select("at,shares,cents,buyer_id,seller_id").eq("market_id", league.id).eq("athlete_id", a.id).order("at", { ascending: false }).limit(8)); if (my !== token) return;
    if (ts.some(t => [t.buyer_id, t.seller_id].some(id => id && !names[id]))) { await loadLeague(); if (my !== token) return; }   // someone joined since
    const nm = id => id ? esc(names[id]?.display_name || "?") : "Market maker";
    $("#trades").innerHTML = ts.map(t => `<div class="small">${new Date(t.at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}: ${nm(t.buyer_id)} bought ${t.shares} from ${nm(t.seller_id)} for ${cents(t.cents)}</div>`).join("") || `<span class="dim">None yet.</span>`;
  };
  const refreshAll = () => Promise.all([loadOwn(), loadBook(), loadMine(), loadTrades()]).catch(e => { out.innerHTML = fail(e); });
  const refresh = async () => {
    const shares = parseInt(n.value, 10), s2 = ++seq; preview = null; go.disabled = true; out.innerHTML = "";
    if (!(shares > 0) || (kind === "limit" && !(parseFloat(lp.value) > 0))) { idle(); return; }
    go.textContent = "Checking price…"; pv.innerHTML = "";
    try {
      const r = await rpc("place_order", { p_market: league.id, p_athlete: a.id, p_side: side, p_kind: kind, p_shares: shares,
        p_limit_cents: kind === "limit" ? Math.round(parseFloat(lp.value) * 100) : null, p_preview: true });
      if (s2 !== seq) return;
      preview = r; go.disabled = kind === "market" && !(r.filled > 0);   // nothing to fill: no price to send
      go.textContent = kind === "limit" ? `Place ${side} order` : r.filled > 0 ? `${verb()} ${r.filled} ${unitWord(a, r.filled)} for ${cents(r.cents)}` : verb();
      pv.innerHTML = r.filled > 0 ? `<span>${side === "buy" ? "Would cost you" : "Would bring you"}</span><b class="num total">${cents(r.cents)}</b>
          <span>${side === "buy" ? "Bought" : "Sold"} right away</span><span class="num">${r.filled} of ${r.shares}</span>
          <span>Average price per ${u}</span><span class="num">${cents(r.cents / r.filled)}</span>` :
        `<span class="dim">${kind === "limit" ? "Nobody takes this price yet." : `Nothing can ${side === "buy" ? "be bought" : "be sold"} right now.`}</span><span></span>`;
      pv.innerHTML += kind === "limit" && r.waiting > 0 ? `<span>Waits in the book until someone takes your price</span><span class="num">${r.waiting}</span>` : "";
      if (kind === "market" && r.dropped > 0) pv.innerHTML += `<span>Not ordered (not available right now)</span><span class="num">${r.dropped}</span>`;
      if (r.market_maker_out) pv.innerHTML += `<span class="dim">${ix ? `Closed while ${a.sport} games are on.` : "The market maker is out while this team plays; only other players can trade with you."}</span><span></span>`;
    } catch (e) { if (s2 === seq) { pv.innerHTML = ""; go.textContent = verb(); out.innerHTML = fail(plain(a, e)); } }
  };
  go.onclick = async () => {
    if (!preview) return; go.disabled = true; const shares = parseInt(n.value, 10);
    go.textContent = kind === "limit" ? "Placing order…" : side === "buy" ? "Buying…" : "Selling…";
    try {
      const r = await rpc("place_order", { p_market: league.id, p_athlete: a.id, p_side: side, p_kind: kind, p_shares: shares,
        p_limit_cents: kind === "limit" ? Math.round(parseFloat(lp.value) * 100) : preview.worst_cents, p_preview: false });
      n.value = ""; preview = null; idle(); pv.innerHTML = "";
      out.innerHTML = `<div class="msg ok">` + (r.filled ? `${side === "buy" ? "Bought" : "Sold"} ${r.filled} of ${r.shares} ${r.ticker} for ${cents(r.cents)}` : `Order placed: ${r.shares} ${r.ticker}`) +
        (r.waiting ? `; ${r.waiting} waiting in the book` : "") + (r.dropped ? `; ${r.dropped} not ordered` : "") + `.${r.filled ? (side === "buy" ? " Done: they're in your Portfolio." : " Done: the money is in your cash.") : " It's listed under Your open orders below."}</div>`;
      refreshAll();
    } catch (e) { refresh(); out.innerHTML = fail(plain(a, e)); }   // after refresh(), which clears old messages
  };
  n.oninput = lp.oninput = refresh;
  all.onclick = () => { if (own && own.free > 0) { n.value = own.free; refresh(); } };   // fills the box; the Sell button still confirms
  $("#trade").onclick = e => {
    const d = e.target.dataset;
    if (d.s || d.k) {
      side = d.s || side; kind = d.k || kind; go.textContent = verb();
      go.classList.toggle("sell", side === "sell"); go.classList.toggle("buy", side === "buy");
      $("#trade").querySelectorAll("[data-s]").forEach(b => b.classList.toggle("on", b.dataset.s === side));
      $("#trade").querySelectorAll("[data-k]").forEach(b => b.classList.toggle("on", b.dataset.k === kind));
      lp.style.display = kind === "limit" ? "" : "none"; explain(); refresh();
    }
  };
  $("#mine").onclick = async e => { const c = e.target.dataset.c; if (!c) return; try { await rpc("cancel_order", { p_order: +c }); refreshAll(); } catch (err) { out.innerHTML = fail(err); } };
  explain(); idle();
  await refreshAll();
  (ix ? loadMembers(a, my) : loadOutlook(a, my)).catch(e => { if (my === token) $("#ol").innerHTML = fail(e); });
  loadHistory(a, my).catch(e => { if (my === token) $("#ph").innerHTML = fail(e); });
  pollTimer = setInterval(() => { if (!document.hidden && my === token) Promise.all([loadBook(), loadMine(), loadTrades()]).catch(() => {}); }, 5000);
}

// ---- Portfolio
async function portfolio() {
  const my = ++token;
  await loadLeague(); if (my !== token) return; if (!league) { view.innerHTML = needLeague(); return; }
  const [acct, list] = await Promise.all([rpc("my_account", { p_market: league.id }), loadAthletes()]);
  if (my !== token) return;
  const by = Object.fromEntries(list.map(a => [a.id, a]));
  // Net worth counts shares at fair value; "sell now" is what selling everything to the market maker would bring.
  const worth = acct.net_worth_cents, start = acct.starting_cents || league.starting_cents, gain = worth - start;
  const sellNow = acct.sell_now_cents, gap = sellNow - worth;
  const athleteOf = h => by[h.athlete_id] || { ticker: "?", name: h.athlete_id, team: "" };
  view.innerHTML = `
    <div class="hero"><div class="label">Net worth ${help("winning")}</div><div class="big" style="margin-top:4px">${cents(worth)}</div>
      <div class="chg"><span class="pill ${cls(gain)}">${gain > 0 ? "▲" : gain < 0 ? "▼" : ""} ${cents(Math.abs(gain))} (${pct(gain / start)})</span><span class="dim small">since the start (${cents(start)})</span></div></div>
    <div class="card" id="hist"><span class="dim small">Loading…</span></div>
    <div class="tiles">
      <div class="tile"><span class="label">Cash</span><b>${cents(acct.cash_cents)}</b></div>
      <div class="tile"><span class="label">Free to spend</span><b>${cents(acct.free_cents)}</b></div>
      <div class="tile"><span class="label">Shares at fair value</span><b>${cents(acct.holdings_cents)}</b></div>
      <div class="tile"><span class="label">Set aside for waiting orders</span><b>${cents(acct.set_aside_cents)}</b></div>
      <div class="tile wide"><span class="label">If you sold everything now</span><span class="num"><b style="display:inline">${cents(sellNow)}</b>${acct.holdings.length ? ` <span class="dim small">(${cents(gap)})</span>` : ""}</span></div></div>
    <h2>Holdings</h2>${acct.holdings.length ? `<p class="dim small count">To sell, tap <b>Sell</b> next to a holding. You see what you'd get before anything happens.</p>` : ""}<div class="card">${acct.holdings.length ? `<table class="holds"><tr><th>Holding</th><th class="num">Shares</th><th class="num">Fair value</th><th class="num">Sell now</th></tr>
      ${acct.holdings.map(h => { const a = athleteOf(h); return `<tr><td><div class="who">${av(a.name, isIndex(a) ? a.ticker : a.team, "sm")}<div><a href="#/athlete/${a.ticker}">${esc(label(a))}</a><div class="dim small">${a.ticker} · ${isIndex(a) ? `${a.sport} index, closes during games` : a.team}</div>
          ${h.shares > (h.set_aside || 0) ? `<a class="chip small sellgo" href="#/athlete/${a.ticker}/sell">Sell</a>` : ""}</div></div></td>
        <td class="num">${h.shares}${isIndex(a) ? ` <span class="dim small">units</span>` : ""}${h.set_aside ? `<div class="dim small">${h.set_aside} for sale</div>` : ""}</td><td class="num">${cents(h.value_cents)}</td>
        <td class="num dim">${cents(h.sell_cents)}</td></tr>`; }).join("")}</table>
      <div class="dim small" style="margin-top:6px">Sell now: what the market maker would pay for all your shares of that athlete at once, after the spread and the drop a big sale causes.</div>` : `<span class="dim">Nothing yet. Pick an athlete on the Market screen.</span>`}</div>
    <h2>Open orders</h2><div id="oo" class="card">${acct.open_orders.map(o => { const a = by[o.athlete_id]; return `<div class="kv small"><span>${o.side === "buy" ? "Buy" : "Sell"} ${o.remaining} <a href="#/athlete/${a.ticker}">${a.ticker}</a> at ${cents(o.limit_cents)}</span><button class="chip small" data-c="${o.id}">Cancel</button></div>`; }).join("") || `<span class="dim">None.</span>`}</div><div id="out"></div>`;
  $("#oo").onclick = async e => { const c = e.target.dataset.c; if (!c) return; try { await rpc("cancel_order", { p_order: +c }); portfolio(); } catch (err) { $("#out").innerHTML = fail(err); } };
  rpc("account_history", { p_market: league.id }).then(rows => { if (my === token) accountHistory(rows, start); })
    .catch(e => { if (my === token) $("#hist").innerHTML = fail(e); });
}

// Account value at the end of each day (cash + shares at that morning's fair value), against the starting cash.
function accountHistory(rows, start) {
  const el = $("#hist");
  if (rows.length < 2) { el.innerHTML = `<span class="dim small">Your chart starts tomorrow: one point a day, after each overnight update.</span>`; return; }
  const first = rows[0], last = rows[rows.length - 1], hi7 = rows[Math.max(0, rows.length - 8)];
  const best = rows.reduce((b, r) => r.value_cents > b.value_cents ? r : b);
  el.innerHTML = `<div id="hc"></div><div id="hr" class="small" style="min-height:20px"></div>
    <div class="kv small" style="margin-top:10px">
      <span>${day(first.day)} → today</span><span class="num">${cents(first.value_cents)} → <b>${cents(last.value_cents)}</b> <span class="${cls(last.value_cents - first.value_cents)}">${pct(last.value_cents / first.value_cents - 1)}</span></span>
      ${rows.length > 7 ? `<span>Last 7 days</span><span class="num ${cls(last.value_cents - hi7.value_cents)}">${pct(last.value_cents / hi7.value_cents - 1)}</span>` : ""}
      <span>Best day</span><span class="num">${cents(best.value_cents)} (${day(best.day)})</span></div>
    <div class="dim small" style="margin-top:8px">Line: account value &nbsp; <span>┅</span> starting cash</div>`;
  fit($("#hc"), () => valueChart($("#hc"), $("#hr"), rows, start));
}
function valueChart(el, readout, rows, start) {
  const B = chartBox(el); B.l = 62;
  const vals = rows.map(r => r.value_cents / 100);
  let lo = Math.min(start / 100, ...vals), hi = Math.max(start / 100, ...vals);
  const pad = (hi - lo) * 0.08 || Math.max(hi * 0.02, 1); lo = Math.max(0, lo - pad); hi += pad;
  const n = rows.length, x = i => B.l + (n === 1 ? 0.5 : i / (n - 1)) * (B.w - B.l - B.r);
  const y = v => B.t + (1 - (v - lo) / (hi - lo)) * (B.h - B.t - B.b);
  const line = vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const whole = v => money(v, 0);
  el.innerHTML = `<svg ${svgNS} viewBox="0 0 ${B.w} ${B.h}" width="100%" height="${B.h}" style="display:block;touch-action:pan-y" role="img" aria-label="Account value by day">
    ${yTicks(lo, hi, whole, B, y)}
    <line x1="${B.l}" x2="${B.w - B.r}" y1="${y(start / 100)}" y2="${y(start / 100)}" stroke="var(--dim)" stroke-dasharray="4 4"/>
    <text x="${B.l}" y="${B.h - 5}" font-size="11" fill="var(--dim)">${day(rows[0].day)}</text>
    <text x="${B.w - B.r}" y="${B.h - 5}" font-size="11" fill="var(--dim)" text-anchor="end">${day(rows[n - 1].day)}</text>
    ${trendLine(line, x(0), x(n - 1), B.h - B.b, vals[n - 1] >= start / 100)}
    <line class="guide" y1="${B.t}" y2="${B.h - B.b}" stroke="var(--dim)" stroke-dasharray="3 3" style="display:none"/>
    <circle class="spot" r="5.5" fill="var(--ink)" stroke="var(--card)" stroke-width="2.5" style="display:none"/></svg>`;
  const svg = el.firstElementChild, spot = svg.querySelector(".spot"), xs = rows.map((_, i) => x(i));
  const show = i => {
    const r = rows[i], prev = rows[i - 1];
    spot.setAttribute("cx", xs[i]); spot.setAttribute("cy", y(vals[i])); spot.style.display = "";
    readout.innerHTML = `${day(r.day)}: <b>${cents(r.value_cents)}</b> <span class="dim">(cash ${cents(r.cash_cents)} + shares ${cents(r.holdings_cents)})</span>` +
      (prev ? ` <span class="${cls(r.value_cents - prev.value_cents)}">${pct(r.value_cents / prev.value_cents - 1)} on the day</span>` : "");
  };
  bindHover(svg, xs, show, svg.querySelector(".guide")); show(n - 1);
}

// ---- League: leaderboard, tap a player for holdings
async function leaguePage(arg) {
  const my = ++token;
  await loadLeague(); if (my !== token) return; if (!league) { view.innerHTML = needLeague(); return; }
  if (arg) return player(decodeURIComponent(arg), my);
  const [lb, acct] = await Promise.all([rpc("leaderboard", { p_market: league.id }), rpc("my_account", { p_market: league.id })]); if (my !== token) return;
  const meId = acct.member_id;
  const week = iso => Math.max(1, Math.ceil((new Date(iso) - new Date(league.starts_on + "T00:00:00")) / 6048e5));
  const st = r => r.starting_cents || league.starting_cents;
  view.innerHTML = `<div class="hero"><h1>${esc(league.name)}</h1><div class="dim small" style="margin-top:4px">${dates(league)}${isUniversal(league) ? ` · ${lb.length} players` : ` · code <b>${league.join_code}</b>`}</div></div>
    <div class="card"><table><tr><th>#</th><th>Player</th><th class="num">Net worth ${help("winning")}</th></tr>
    ${lb.map((r, i) => `<tr${r.member_id === meId ? ' class="me"' : ""}><td><span class="rank${i < 3 ? " r" + (i + 1) : ""}">${i + 1}</span></td><td><div class="who">${av(r.display_name, r.member_id, "sm")}<div><a href="#/league/${r.member_id}">${esc(r.display_name)}</a>${week(r.joined_at) > 1 ? `<div class="dim small">joined week ${week(r.joined_at)}</div>` : ""}</div></div></td>
      <td class="num">${cents(r.net_worth_cents)}<div class="dim small ${cls(r.net_worth_cents - st(r))}">${r.net_worth_cents >= st(r) ? "+" : ""}${cents(r.net_worth_cents - st(r))}</div>
        ${r.sell_now_cents != null && r.sell_now_cents !== r.net_worth_cents ? `<div class="dim small">sell now ${cents(r.sell_now_cents)}</div>` : ""}</td></tr>`).join("")}</table></div>`;
}
async function player(id, my) {
  const [ts, list] = await Promise.all([q(sb.from("trades").select("athlete_id,shares,buyer_id,seller_id,at,cents").eq("market_id", league.id).or(`buyer_id.eq.${id},seller_id.eq.${id}`).order("at", { ascending: false })), loadAthletes()]);
  if (my !== token) return;
  const by = Object.fromEntries(list.map(a => [a.id, a])), held = {};
  ts.forEach(t => held[t.athlete_id] = (held[t.athlete_id] || 0) + (t.buyer_id === id ? t.shares : -t.shares));
  view.innerHTML = `<a class="back" href="#/league">‹ League</a><h2 style="margin-top:4px;font-size:24px">${av(names[id]?.display_name || "Player", id)} ${esc(names[id]?.display_name || "Player")}</h2>
    <div class="card"><b>Holdings</b>${Object.entries(held).filter(([, s]) => s > 0).map(([a, s]) => `<div class="kv small"><span>${esc(label(by[a]))} <span class="dim">${by[a].ticker}</span></span><span class="num">${s} ${isIndex(by[a]) ? "units" : "sh"}</span></div>`).join("") || `<div class="dim">None.</div>`}</div>
    <div class="card"><b>Recent trades</b>${ts.slice(0, 15).map(t => `<div class="small">${new Date(t.at).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}: ${t.buyer_id === id ? "bought" : "sold"} ${t.shares} ${by[t.athlete_id].ticker} for ${cents(t.cents)}</div>`).join("") || `<div class="dim">None.</div>`}</div>`;
}

// ---- Morning report: the whole NFL week (Tuesday to Monday), so a quiet Monday night doesn't hide Sunday's dividends
const weekStart = iso => {   // the Tuesday on or before an Eastern day (YYYY-MM-DD)
  const t = new Date(iso + "T12:00:00Z");
  t.setUTCDate(t.getUTCDate() - (t.getUTCDay() + 5) % 7);
  return t.toISOString().slice(0, 10);
};

// The overnight report's index lines: the biggest moves of the day, with what each unit paid.
function indexMoves(xs) {
  const moved = xs.filter(x => x.nav_before).map(x => ({ ...x, ch: x.nav / x.nav_before - 1 }))
    .sort((p, q2) => Math.abs(q2.ch) - Math.abs(p.ch)).slice(0, 6);
  if (!moved.length) return "";
  return `<div class="card"><b>Indexes ${help("indexes")}</b><table>${moved.map(x => `<tr><td><a href="#/athlete/${esc(x.ticker)}">${esc(x.name)} index</a> <span class="dim small">${esc(x.ticker)}</span></td>
    <td class="num">${money(x.nav_before)} → ${money(x.nav)}</td><td class="num ${cls(x.ch)}">${pct(x.ch)}</td>
    <td class="num dim">${x.dividend_per_unit ? money(x.dividend_per_unit, 3) + "/unit" : ""}</td></tr>`).join("")}</table></div>`;
}

async function report() {
  const my = ++token;
  await loadLeague(); if (my !== token) return; if (!league) { view.innerHTML = needLeague(); return; }
  // One report per sport and day since db/migrations/010 ("*" also reads reports written before season_id existed).
  const [recent, acct] = await Promise.all([
    q(sb.from("reports").select("*").eq("market_id", league.id).order("day", { ascending: false }).order("made_at", { ascending: false }).limit(30)),
    rpc("my_account", { p_market: league.id }).catch(() => null)]);   // only to point out your own lines
  if (my !== token) return;
  if (!recent.length) { view.innerHTML = `<h2 style="margin-top:0">Morning report</h2><div class="card dim">No report yet. The first one arrives the morning after the first games.</div>`; return; }
  const from = weekStart(recent[0].day), rows = recent.filter(x => x.day >= from);
  const several = new Set(rows.map(x => x.season_id || "")).size > 1;
  const meId = acct && acct.member_id;
  const meIn = r => (r.players || []).find(p => meId && p.member_id === meId);
  const myName = (meId && names[meId]?.display_name) || rows.map(x => meIn(x.body)?.display_name).find(Boolean);
  const held = {};
  if (acct) { const list = await loadAthletes(); if (my !== token) return;
    const by = Object.fromEntries(list.map(a => [a.id, a]));
    acct.holdings.forEach(h => { if (by[h.athlete_id]) held[by[h.athlete_id].ticker] = h.shares; }); }
  const yours = t => held[t] ? ` <span class="pill hold">You own ${held[t]}</span>` : "";
  const who = (name, ticker) => `${esc(name)} <span class="dim small">${esc(ticker)}</span>${yours(ticker)}`;
  const mover = m => `<tr><td>${who(m.name, m.ticker)}<div class="dim small">${money(m.before)} → ${money(m.after)}</div></td><td class="num ${cls(m.change)}">${m.change > 0 ? "+" : ""}${(m.change * 100).toFixed(1)}%</td></tr>`;
  const standings = (ps, paidOf) => `<table><tr><th>Player</th><th class="num">Dividends</th><th class="num">Net worth</th></tr>
    ${ps.map(p => `<tr${meId && p.member_id === meId ? ' class="me"' : ""}><td>${esc(p.display_name)}</td><td class="num dim">+${cents(paidOf(p))}</td><td class="num">${cents(p.net_worth_cents)}</td></tr>`).join("")}</table>`;
  // The week: dividends added up over every day and sport, net worth from the newest report (the last one written).
  const paid = {};
  rows.forEach(x => (x.body.players || []).forEach(p => { paid[p.display_name] = (paid[p.display_name] || 0) + (p.dividend_cents || 0); }));
  const days = [...new Set(rows.map(x => x.day))];
  const span = days.length > 1 ? `${day(days[days.length - 1])} to ${day(days[0])}` : day(days[0]);
  const me = (rows[0].body.players || []).find(p => p.display_name === myName);
  const mine = me ? `<div class="card" id="yourweek"><div class="label">Dividends paid to you this week</div><div class="big">${cents(paid[myName] || 0)}</div>
    <div class="small" style="margin-top:6px">${paid[myName] ? "Already added to your cash." : "None yet. You're paid when an athlete you own plays and scores."} Your net worth in this report: <b>${cents(me.net_worth_cents)}</b>.</div></div>` : "";
  const week = `<div class="card"><b>This week so far (games ${span})</b>${standings(rows[0].body.players || [], p => paid[p.display_name] || 0)}</div>`;
  const ordered = [...rows].sort((a, b) => b.day.localeCompare(a.day) || String(a.season_id || "").localeCompare(String(b.season_id || "")));
  const oneDay = ({ day: d, body: r, season_id: sid }) => {
    const m = meIn(r), games = r.games || [];
    const market = `${(r.gainers || []).length ? `<div class="card"><b>Prices up the most</b><table>${r.gainers.map(mover).join("")}</table></div>` : ""}
      ${(r.losers || []).length ? `<div class="card"><b>Prices down the most</b><table>${r.losers.map(mover).join("")}</table></div>` : ""}
      ${(r.indexes || []).length ? indexMoves(r.indexes) : ""}
      ${(r.busiest || []).length ? `<div class="card"><b>Most traded in your league</b>${r.busiest.map(b => `<div class="small">${who(b.name, b.ticker)}: ${b.shares} shares in ${b.trades} trade${b.trades === 1 ? "" : "s"}</div>`).join("")}</div>` : ""}
      ${(r.group_checks || []).length ? `<div class="card"><b>Weekly group re-check</b><div class="dim small">How much each group paid in dividends compared with what its prices promised. Prices are adjusted to match.</div>${r.group_checks.map(c => `<div class="small">${esc(c.group)}: paid ${c.ratio == null ? "n/a" : Math.round(c.ratio * 100) + "%"} of promise</div>`).join("")}</div>` : ""}`.trim();
    return `<h2>${several && sid ? esc(sportOf(sid)) + ": games" : "Games"} on ${day(d)}</h2>
    ${m ? `<p class="small youday">${m.dividend_cents ? `You were paid <b class="up">${cents(m.dividend_cents)}</b> in dividends for these games.` : "You got no dividends from these games."}</p>` : ""}
    ${games.length ? `<div class="card small">${games.map(esc).join("<br>")}</div>` : ""}
    ${(r.overnight_fills || []).length ? `<div class="card"><b>Filled overnight</b><div class="dim small">Waiting orders that went through.</div>${r.overnight_fills.map(f => `<div class="small">${esc(f.display_name)}'s ${f.side === "buy" ? "buy" : "sale"} of ${f.shares} ${esc(f.ticker)}${f.kind === "limit" ? ` at ${cents(f.limit_cents)}` : ""} filled at ${cents(f.cents / f.shares)} overnight</div>`).join("")}</div>` : ""}
    <div class="card"><b>Who got paid</b>${standings(r.players || [], p => p.dividend_cents)}</div>
    ${(r.top_dividends || []).length ? `<div class="card"><b>Best games: biggest dividends</b><table><tr><th>Athlete</th><th class="num">Fantasy points</th><th class="num">Paid per share</th></tr>${r.top_dividends.map(t => `<tr><td>${who(t.name, t.ticker)}</td><td class="num">${t.points.toFixed(2)}</td><td class="num">${money(t.per_share, 3)}</td></tr>`).join("")}</table></div>` : ""}
    ${market ? `<details class="more"><summary>Price changes and market news</summary>${market}</details>` : ""}`;
  };
  view.innerHTML = `<h2 style="margin-top:0">Morning report</h2>
    <p class="dim small">What the games did. A <b>dividend</b> is cash you're paid for each share of an athlete who played. <b>Net worth</b> is your cash plus your shares.</p>
    ${mine}${week}${ordered.map(oneDay).join("")}
    <div class="helpline dim">What happens overnight: <a href="#/rules/day">a day in the game</a></div>`;
}

// ---- How it works (same page as web/rules.html)
async function rules(section) {
  const my = ++token;
  const page = new DOMParser().parseFromString(await (await fetch("rules.html")).text(), "text/html");
  if (my !== token) return;
  view.innerHTML = `<div class="rules">${page.querySelector("main").innerHTML}</div>`;
  view.querySelectorAll('.rules a[href^="#"]:not([href^="#/"])').forEach(a => { a.href = "#/rules/" + a.getAttribute("href").slice(1); });
  const target = section && document.getElementById(section);
  if (target) target.scrollIntoView();
}

// ---- Banner: a day before today (Eastern) still has an unprocessed game after 10 a.m. Eastern
// Every other game is paid, but one (or a few) was set aside because its box score doesn't add up.
const asideNote = gs => {
  const one = gs.length === 1, sports = [...new Set(gs.map(g => sportOf(g.season_id)))].join(" and ");
  return `<div class="warn"><b>${one ? "One game hasn't" : `${gs.length} games haven't`} paid yet:</b> ${gs.map(g => `${esc(g.away)} at ${esc(g.home)} (${day(g.day)})`).join(", ")}. The stats we got for ${one ? "it" : "them"} don't add up, so we're waiting for a correction. Dividends go to whoever held shares when the game started. Until then the market maker is out for ${one ? "those two teams" : "those teams"} and the ${sports} indexes. Every other game up to yesterday is paid.</div>`;
};
let bannerAsk = 0;   // checked on every screen change; only the newest answer is shown
async function banner() {
  const ask = ++bannerAsk;
  try {
    const f = (o) => new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", ...o });
    const today = easternToday();
    const hour = +f({ hour: "numeric", hour12: false }).format(new Date()) % 24;
    const [late, st] = await Promise.all([
      q(sb.from("games").select("id,status,season_id,day,home,away,set_aside_at").in("season_id", leagueSeasons()).lt("day", today).is("processed_at", null)),
      q(sb.from("robot_status").select("stop_reason").in("season_id", leagueSeasons()))]);
    if (ask !== bannerAsk) return;
    const pending = late.filter(g => !["STATUS_POSTPONED", "STATUS_CANCELED"].includes(g.status));   // the robot skips these
    const why = st.find(s => s.stop_reason)?.stop_reason.replace(/\.\s*$/, "");
    const aside = pending.filter(g => g.set_aside_at);   // left out by hand (robot_set_aside) until its box score is fixed
    $("#banner").innerHTML = !pending.length || hour < 10 ? "" : aside.length === pending.length && !why ? asideNote(aside) :
      `<div class="warn"><b>Overnight update delayed.</b> ${esc(why || "The overnight update hasn't run yet")}. Prices and dividends will catch up when it does.</div>`;
  } catch (e) { if (ask === bannerAsk) $("#banner").innerHTML = ""; }
}

function route() {
  clearInterval(pollTimer);
  document.body.classList.toggle("out", !user);   // no tab bar until signed in
  if (!user) { document.querySelectorAll("nav a").forEach(a => a.classList.remove("on")); return signin(); }
  const [, tab, arg, extra] = (location.hash || "#/market").split("/");
  const navTab = { athlete: "market", rules: "me" }[tab] || tab;   // How it works lives inside Profile
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("on", a.dataset.tab === navTab));
  window.scrollTo(0, 0);
  banner();
  const run = tab === "athlete" ? () => athlete(decodeURIComponent(arg), extra) : tab === "portfolio" ? portfolio : tab === "league" ? () => leaguePage(arg) :
    tab === "leagues" ? leagues : tab === "report" ? report : tab === "rules" ? () => rules(arg) : tab === "me" ? me : market;
  run().catch(e => { view.innerHTML = fail(e); });
}
async function start() {
  const { data } = await sb.auth.getSession();
  user = data.session?.user || null;
  applyTheme();   // me.js: sets the browser bar colour for the chosen appearance
  $("#season").textContent = SS.season;
  if (user) { await loadLeague().catch(() => {});
    if (new URLSearchParams(location.search).get("join")) location.hash = "#/leagues"; }
  route();
}
window.addEventListener("hashchange", route);
// A home-screen app comes back without reloading, so check the banner again.
document.addEventListener("visibilitychange", () => { if (!document.hidden && user) banner(); });
start();
