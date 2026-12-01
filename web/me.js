// The Profile tab: who you are, your achievements, and settings. Loaded before app.js and uses its helpers ($, q, rpc,
// cents, esc, av, store, user, league...) only when called. Achievements are worked out here from rows the phone may
// already read (your trades, dividends, orders, holdings and leaderboards): badges only, nothing to do with money.

// ---- Appearance: dark by default; light or "match my phone" if chosen. index.html sets it before the page draws.
const THEMES = [["dark", "Dark"], ["light", "Light"], ["auto", "Match my phone"]];
const themeChoice = () => { const t = store.get("theme"); return THEMES.some(([k]) => k === t) ? t : "dark"; };
const phoneLight = () => window.matchMedia && matchMedia("(prefers-color-scheme: light)").matches;
function applyTheme() {
  const t = themeChoice(), light = t === "light" || (t === "auto" && phoneLight());
  document.documentElement.dataset.theme = light ? "light" : "dark";
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = light ? "#f4f5f9" : "#0a0d14";
}
if (window.matchMedia) matchMedia("(prefers-color-scheme: light)").addEventListener?.("change", applyTheme);

// ---- Achievements
const DAY_MS = 864e5;
const easternDay = iso => new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date(iso));
const ACHIEVEMENTS = [
  { group: "Getting started", items: [
    ["first-trade", "🔔", "Opening Bell", "Make your first trade."],
    ["first-dividend", "💵", "Payday", "Get your first dividend."],
    ["limit", "🎯", "Name Your Price", "Place a limit order."],
    ["p2p", "🤝", "Handshake Deal", "Trade with another player, not the market maker."],
    ["universal", "🌐", "Citizen of the World", "Join the universal market."]] },
  { group: "Building a portfolio", items: [
    ["own5", "🧺", "Spread the Risk", "Own 5 different athletes at once in one league."],
    ["own10", "📋", "Full Roster", "Own 10 different athletes at once in one league."],
    ["bigbet", "🐋", "Big Bet", "Own $25,000 of one athlete at fair value."]] },
  { group: "Dividends", items: [
    ["games5", "📅", "Steady Income", "Get dividends from 5 different games."],
    ["bigcheck", "💰", "Big Check", "Get a single dividend of $500 or more."],
    ["div5k", "🏦", "Dividend Machine", "Earn $5,000 in dividends in all."]] },
  { group: "Trading", items: [
    ["diamond", "💎", "Diamond Hands", "Hold an athlete 30 days without selling a share."],
    ["buylow", "📈", "Buy Low, Sell High", "Sell an athlete for 20% more a share than you paid."],
    ["regular", "🗓️", "Regular", "Trade on 7 different days."],
    ["busy", "⚡", "Busy Day", "Make 10 trades in one day."]] },
  { group: "Winning", items: [
    ["green", "🌱", "In the Green", "Have a net worth above your starting money."],
    ["up10", "🚀", "Up 10%", "Have a net worth 10% above your starting money."],
    ["podium", "🥉", "Podium", "Be in the top 3 of a league with at least 4 players."],
    ["top", "🏆", "Top of the Table", "Be #1 in a league with at least 3 players."],
    ["champ", "👑", "Champion", "Be #1 when a league ends (at least 3 players)."]] },
];

// Pages of 1,000 rows (a phone's request stops there).
async function everyRow(make) {
  let out = [];
  for (let i = 0; ; i += 1000) { const rows = await q(make().range(i, i + 999)); out = out.concat(rows); if (rows.length < 1000) return out; }
}

async function loadMe() {
  const mine = await q(sb.from("members").select("id,market_id,display_name,joined_at,starting_cents").eq("user_id", user.id));
  if (!mine.length) return { mine, markets: [], trades: [], divs: [], orders: [], boards: {}, accounts: {} };
  const ids = mine.map(m => m.id), list = ids.join(",");
  const [markets, trades, divs, orders, boards, accounts] = await Promise.all([
    q(sb.from("markets").select("id,name,kind,starts_on,ends_on").in("id", mine.map(m => m.market_id))),
    everyRow(() => sb.from("trades").select("id,market_id,athlete_id,at,buyer_id,seller_id,shares,cents").or(`buyer_id.in.(${list}),seller_id.in.(${list})`).order("id")),
    everyRow(() => sb.from("dividends").select("market_id,game_id,member_id,cents").in("member_id", ids).order("game_id")),
    everyRow(() => sb.from("orders").select("id,kind,placed_at").in("member_id", ids).order("id")),
    Promise.all(mine.map(m => rpc("leaderboard", { p_market: m.market_id }).catch(() => []))),
    Promise.all(mine.map(m => rpc("my_account", { p_market: m.market_id }).catch(() => null)))]);
  const byMarket = arr => Object.fromEntries(mine.map((m, i) => [m.market_id, arr[i]]));
  return { mine, markets, trades, divs, orders, boards: byMarket(boards), accounts: byMarket(accounts) };
}

// Returns { id: { done, when, have, need } } for every achievement. `have/need` drive the progress bar.
function scoreAchievements(d) {
  const me = new Set(d.mine.map(m => m.id)), today = easternToday();
  const r = {}, set = (id, done, when, have, need) => r[id] = { done: !!done, when: done ? when || null : null, have, need };
  const t = d.trades;
  set("first-trade", t.length, t[0] && easternDay(t[0].at), t.length, 1);
  set("first-dividend", d.divs.length, null, d.divs.length, 1);
  const lim = d.orders.find(o => o.kind === "limit");
  set("limit", lim, lim && easternDay(lim.placed_at), lim ? 1 : 0, 1);
  const p2p = t.find(x => x.buyer_id && x.seller_id);
  set("p2p", p2p, p2p && easternDay(p2p.at), p2p ? 1 : 0, 1);
  const uni = d.markets.find(m => m.kind === "universal"), uniMember = uni && d.mine.find(m => m.market_id === uni.id);
  set("universal", uniMember, uniMember && easternDay(uniMember.joined_at), uniMember ? 1 : 0, 1);

  // Walk each league's trades in order: positions held at once, holding streaks without a sale, buy prices.
  let most = 0, mostWhen = { 5: null, 10: null }, diamond = null, bestStreak = 0, buyLow = null;
  const pos = {}, streak = {}, cheapest = {};
  for (const x of t) {
    const mine = me.has(x.buyer_id) ? "buy" : "sell", key = x.market_id + "|" + x.athlete_id, at = new Date(x.at).getTime();
    const per = x.cents / x.shares;
    if (mine === "buy") {
      if (!(pos[key] > 0)) streak[key] = at;
      pos[key] = (pos[key] || 0) + x.shares;
      cheapest[key] = Math.min(cheapest[key] ?? Infinity, per);
    } else {
      if (streak[key] != null && at - streak[key] >= 30 * DAY_MS && !diamond) diamond = easternDay(new Date(streak[key] + 30 * DAY_MS).toISOString());
      if (streak[key] != null) bestStreak = Math.max(bestStreak, (at - streak[key]) / DAY_MS);
      if (!buyLow && cheapest[key] && per >= 1.2 * cheapest[key]) buyLow = easternDay(x.at);
      pos[key] = (pos[key] || 0) - x.shares;
      streak[key] = pos[key] > 0 ? at : null;
    }
    const held = Object.keys(pos).filter(k => k.startsWith(x.market_id + "|") && pos[k] > 0).length;
    for (const n of [5, 10]) if (held >= n && !mostWhen[n]) mostWhen[n] = easternDay(x.at);
    most = Math.max(most, held);
  }
  const now = Date.now();
  for (const [key, s] of Object.entries(streak)) if (s != null && pos[key] > 0) {
    bestStreak = Math.max(bestStreak, (now - s) / DAY_MS);
    if (now - s >= 30 * DAY_MS && !diamond) diamond = easternDay(new Date(s + 30 * DAY_MS).toISOString());
  }
  set("own5", mostWhen[5], mostWhen[5], Math.min(most, 5), 5);
  set("own10", mostWhen[10], mostWhen[10], Math.min(most, 10), 10);
  const biggest = Math.max(0, ...Object.values(d.accounts).flatMap(a => (a?.holdings || []).map(h => h.value_cents || 0)));
  set("bigbet", biggest >= 2_500_000, null, Math.min(biggest, 2_500_000) / 100, 25_000);
  set("diamond", diamond, diamond, Math.min(Math.floor(bestStreak), 30), 30);
  set("buylow", buyLow, buyLow, buyLow ? 1 : 0, 1);

  const days = {};
  t.forEach(x => { const k = easternDay(x.at); days[k] = (days[k] || 0) + 1; });
  const dayList = Object.keys(days).sort(), busiest = Math.max(0, ...Object.values(days));
  set("regular", dayList.length >= 7, dayList[6], Math.min(dayList.length, 7), 7);
  set("busy", busiest >= 10, dayList.find(k => days[k] >= 10), Math.min(busiest, 10), 10);

  const games = new Set(d.divs.map(x => x.game_id)).size, total = d.divs.reduce((s, x) => s + x.cents, 0);
  const biggestDiv = Math.max(0, ...d.divs.map(x => x.cents));
  set("games5", games >= 5, null, Math.min(games, 5), 5);
  set("bigcheck", biggestDiv >= 50_000, null, Math.min(biggestDiv, 50_000) / 100, 500);
  set("div5k", total >= 500_000, null, Math.min(total, 500_000) / 100, 5_000);

  // Net worth and rank, league by league (the leaderboard is in rank order).
  let gain = -Infinity, podium = false, top = false, champ = null;
  for (const m of d.mine) {
    const board = d.boards[m.market_id] || [], i = board.findIndex(row => row.member_id === m.id);
    if (i < 0) continue;
    gain = Math.max(gain, board[i].net_worth_cents / m.starting_cents - 1);
    if (i < 3 && board.length >= 4) podium = true;
    if (i === 0 && board.length >= 3) {
      top = true;
      const mk = d.markets.find(x => x.id === m.market_id);
      if (mk && mk.kind !== "universal" && mk.ends_on < today && !champ) champ = mk.ends_on;
    }
  }
  const g = gain === -Infinity ? 0 : gain;
  set("green", g > 0, null, g > 0 ? 1 : 0, 1);
  set("up10", g >= 0.1, null, Math.max(0, Math.min(g, 0.1)) * 100, 10);
  set("podium", podium, null, podium ? 1 : 0, 1);
  set("top", top, null, top ? 1 : 0, 1);
  set("champ", champ, champ, champ ? 1 : 0, 1);
  return r;
}

const ACH_FMT = { bigbet: v => money(v, 0), bigcheck: v => money(v, 0), div5k: v => money(v, 0), up10: v => (v > 0 && v < 1 ? v.toFixed(2) : String(Math.round(v * 10) / 10)) + "%", diamond: v => v + " days" };
function badge([id, icon, name, how], s) {
  const f = ACH_FMT[id] || (v => String(v)), multi = s.need > 1;
  return `<div class="ach${s.done ? " got" : ""}" data-ach="${id}"><span class="ic" aria-hidden="true">${icon}</span><div class="tx"><b>${esc(name)}</b>
    <div class="dim small">${esc(how)}</div>
    ${s.done ? `<div class="small earned">Earned${s.when ? " " + day(s.when) : ""}</div>` :
      multi ? `<div class="prog"><span style="width:${Math.round(100 * s.have / s.need)}%"></span></div><div class="dim small">${f(s.have)} of ${f(s.need)}</div>` : ""}</div></div>`;
}

async function me() {
  const my = ++token;
  view.innerHTML = `<div class="card"><span class="dim small">Loading…</span></div>`;
  const d = await loadMe();
  if (my !== token) return;
  const s = scoreAchievements(d), all = ACHIEVEMENTS.flatMap(g => g.items), got = all.filter(([id]) => s[id].done).length;
  const here = d.mine.find(m => league && m.market_id === league.id) || d.mine[0];
  const name = here ? here.display_name : String(user.email).split("@")[0];
  const since = d.mine.map(m => m.joined_at).sort()[0];
  const divTotal = d.divs.reduce((a, x) => a + x.cents, 0);
  const choice = themeChoice();
  view.innerHTML = `
    <div class="hero"><div class="top">${av(name, user.id, "lg")}<div><h1>${esc(name)}</h1>
      <div class="tick">${esc(user.email)}${since ? ` · playing since ${day(since)}` : ""}</div></div></div></div>
    <div class="tiles">
      <div class="tile"><span class="label">Leagues</span><b>${d.mine.length}</b></div>
      <div class="tile"><span class="label">Trades</span><b>${d.trades.length}</b></div>
      <div class="tile"><span class="label">Dividends earned</span><b>${cents(divTotal)}</b></div>
      <div class="tile"><span class="label">Achievements</span><b>${got} of ${all.length}</b></div></div>
    <h2>Achievements</h2>
    ${ACHIEVEMENTS.map(g => `<div class="label" style="margin:14px 2px 6px">${esc(g.group)}</div><div class="achs">${g.items.map(a => badge(a, s[a[0]])).join("")}</div>`).join("")}
    <div class="dim small" style="margin:8px 2px">Achievements count every league you play in. They're just for fun: no prizes.</div>
    <h2>Settings</h2>
    <div class="card"><div class="label">Appearance</div>
      <div class="bar" id="theme">${THEMES.map(([k, l]) => `<button class="chip${k === choice ? " on" : ""}" data-theme="${k}">${l}</button>`).join("")}</div></div>
    <h2>More</h2>
    <div class="card">
      <a class="mrow" href="#/rules"><span>How it works</span><span class="dim">›</span></a>
      <a class="mrow" href="#/leagues"><span>Leagues</span><span class="dim">›</span></a>
      <p><button class="link" id="so2">Sign out</button></p></div>`;
  $("#theme").onclick = e => {
    const k = e.target.dataset.theme; if (!k) return;
    store.set("theme", k); applyTheme();
    document.querySelectorAll("#theme .chip").forEach(b => b.classList.toggle("on", b.dataset.theme === k));
  };
  $("#so2").onclick = async () => { await sb.auth.signOut(); user = null; league = null; location.hash = "#/signin"; route(); };
}
