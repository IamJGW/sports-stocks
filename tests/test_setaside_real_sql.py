"""test_setaside_late_pay's story on the project's own SQL: db/migrations 001-008, 010-014 and 018 loaded, unedited, into a
throwaway PostgreSQL on this Mac (local socket only, thrown away afterwards), with the real robot code, box-score adapter
and set-aside command. Skipped unless the packages pgserver and psycopg are there (they aren't part of the project):

  <a venv with both>/bin/python tests/test_setaside_real_sql.py

No hosted database, no key: engine.online's web requests are blocked while these run.

Stubbed, because Supabase provides them: the roles anon, authenticated and service_role with Supabase's default grants,
auth.users (id only) and auth.uid(); the clock is UTC, as there. Nothing in public or private is replaced. SqlProject stands in for engine.online's
Project: the same calls, over the socket instead of the web API, as service_role.
Trades and orders dated in the story are inserted as rows (place_order always uses the clock), at the market maker's own SQL
prices. Everything after that is the project's functions."""
import glob
import os
import shutil
import sys
import tempfile
import threading
import unittest
import uuid
from datetime import timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import ROOT  # noqa: E402
from engine import ledger as L, online as ON  # noqa: E402
from engine.online import OnlineError  # noqa: E402
import test_setaside_late_pay as T  # noqa: E402
import test_web_setaside as W  # noqa: E402
from tools import db as DB  # noqa: E402
from tools.upload_season import season_rows  # noqa: E402

try:
    import pgserver
    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb
except ImportError:
    pgserver = None

NUMBERS = ("001", "002", "003", "004", "005", "006", "007", "008", "010", "011", "012", "013", "014")
LATE_REPORT = "018"          # a late game is added to its day's report; the database "before" is the same without it
STUBS = """
create role anon nologin; create role authenticated nologin; create role service_role nologin bypassrls;
"""
PER_DATABASE = """
create schema auth;
create table auth.users (id uuid primary key);
create function auth.uid() returns uuid language sql stable as
  $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
grant usage on schema auth to anon, authenticated, service_role;
grant execute on function auth.uid() to anon, authenticated, service_role;
grant usage on schema public to anon, authenticated, service_role;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public grant all on functions to anon, authenticated, service_role;
alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;
"""
CLOSED = "2026-12-24T18:00:00Z"
DAYS = ("2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29", "2027-01-03")   # after these every other game is paid
SERVER = {}


def setUpModule():
    if pgserver is None:
        raise unittest.SkipTest("needs a local PostgreSQL: the packages pgserver and psycopg aren't installed")

    def refuse(*a, **k):
        raise AssertionError("this test must never use the network")
    SERVER["block"] = mock.patch.object(ON, "_request", refuse)
    SERVER["block"].start()
    SERVER["dir"] = tempfile.mkdtemp(prefix="pgsa", dir="/tmp")
    try:
        SERVER["pg"] = pgserver.get_server(os.path.join(SERVER["dir"], "d"), cleanup_mode="stop")
        SERVER["n"] = 0
        with connect("postgres") as c:
            c.execute(STUBS)
            c.execute("alter system set timezone = 'UTC'")                         # as Supabase's databases are
            c.execute("select pg_reload_conf()")
            c.execute("create database before")
        with connect("before") as c:
            c.execute(PER_DATABASE)
            c.execute(DB.BOOTSTRAP)
            for n in NUMBERS:
                migrate(c, n)
        with connect("postgres") as c:
            c.execute("create database base template before")
        with connect("base") as c:
            migrate(c, LATE_REPORT)
    except BaseException:
        tearDownModule()
        raise


def tearDownModule():
    if "block" in SERVER:
        SERVER.pop("block").stop()
    if "pg" in SERVER:
        SERVER.pop("pg").cleanup()
    if "dir" in SERVER:
        shutil.rmtree(SERVER.pop("dir"), True)


def migrate(c, n):
    path, = glob.glob(os.path.join(ROOT, "db", "migrations", n + "_*.sql"))
    with open(path) as f:
        c.execute("begin;\n" + f.read() + "\n;commit;")


def connect(name):
    uri = SERVER["pg"].get_uri(name)
    if "host=/" not in uri and "%2F" not in uri:
        raise AssertionError("not a local socket")
    return psycopg.connect(uri, autocommit=True)


class SqlProject:
    """engine.online.Project's calls, and what Story asks of its stand-in, on one fresh database."""

    def __init__(self, template="base"):
        SERVER["n"] += 1
        self.name = f"s{SERVER['n']}"
        with connect("postgres") as c:
            c.execute(f"create database {self.name} template {template}")
        self.c = connect(self.name)
        self.sent, self.market, self.who = [], None, {}

    # ---- as Project

    def rpc(self, name, _conn=None, **args):
        if name == "robot_index_day":
            self.sent.append(args)
        q = sql.SQL("select public.{}({})").format(sql.Identifier(name), sql.SQL(", ").join(
            sql.SQL("{} => {}").format(sql.Identifier(k), sql.Placeholder(k)) for k in args))
        vals = {k: Jsonb(v) if isinstance(v, (dict, list)) else v for k, v in args.items()}
        return self._as("service_role", q, vals, conn=_conn)[0][0]

    def _as(self, role, q, vals=None, user=None, conn=None):
        conn = conn or self.c
        try:
            with conn.transaction():
                conn.execute(sql.SQL("set local role {}").format(sql.Identifier(role)))
                conn.execute("select set_config('request.jwt.claim.sub', %s, true)", [str(user or "")])
                cur = conn.execute(q, vals)
                return cur.fetchall() if cur.description else []
        except psycopg.Error as e:
            raise OnlineError(e.diag.message_primary or str(e))

    def select(self, table, order=None, **f):
        where, vals = [sql.SQL("true")], []
        for k, v in f.items():
            if k == "or":                                                       # robot.leagues_to_check's one filter
                head, since = v[1:-1].split(",closed_at.gt.")
                assert head == "closed_at.is.null", v
                where.append(sql.SQL("(closed_at is null or closed_at > %s)"))
                vals.append(since)
                continue
            op, _, x = v.partition(".")
            if op == "in":
                x = [i.strip('"') for i in x[1:-1].split(",")]
            elif op == "cs":
                x = x[1:-1].split(",")
            how = {"eq": "{} = %s", "in": "{} = any (%s)", "cs": "{} @> %s"}[op]
            where.append(sql.SQL(how).format(sql.Identifier(k)))
            vals.append(x)
        q = sql.SQL("select to_jsonb(t) from public.{} t where {}").format(
            sql.Identifier(table), sql.SQL(" and ").join(where))
        if order:
            q += sql.SQL(" order by {}").format(sql.Identifier(order))
        return [r[0] for r in self._as("service_role", q, vals)]

    def insert(self, table, rows):
        cols = sql.SQL(", ").join(sql.Identifier(k) for k in rows[0])
        self._as("service_role", sql.SQL("insert into public.{t} ({c}) select {c} from "
                                         "jsonb_populate_recordset(null::public.{t}, %s)").format(
            t=sql.Identifier(table), c=cols), [Jsonb(rows)])

    # ---- as Story's stand-in

    def one(self, q, *a):
        return self.c.execute(q, a).fetchone()[0]

    def add_season(self, conn):
        sid, rows = season_rows(conn)
        for t in ("seasons", "athletes", "groups"):
            self.insert(t, rows[t])
        return sid

    def add_market(self, _, seasons, starts_on, ends_on):
        """The friends' league. It ends far off, so place_order works whatever day this test runs."""
        users = {w: str(uuid.uuid4()) for w in ("ann", "bob", "cat", "dan", "eve")}
        for u in users.values():
            self.c.execute("insert into auth.users values (%s)", [u])
        self.users = users
        self.market = str(uuid.uuid4())
        self.insert("markets", [{"id": self.market, "name": "Friends", "join_code": "ABCDEF", "created_by": users["ann"],
                                 "starts_on": starts_on, "ends_on": "2099-12-31", "seasons": seasons,
                                 "starting_cents": 10000000,
                                 "mm": self.one("select economy->'market_maker' from public.seasons where id = %s",
                                                seasons[0])}])
        for w, u in users.items():
            self.who[w] = str(uuid.uuid4())
            self.insert("members", [{"id": self.who[w], "market_id": self.market, "user_id": u, "display_name": w,
                                     "starting_cents": 10000000}])

    def _robot_list_indexes(self, season):
        return self.rpc("robot_list_indexes", p_season=season)

    def order(self, who, aid, side, shares, cents, at, filled):
        return self.one("insert into public.orders (market_id, member_id, athlete_id, side, kind, shares, limit_cents,"
                        " remaining, status, placed_at, closed_at) values (%s,%s,%s,%s,'limit',%s,%s,%s,%s,%s,%s)"
                        " returning id", self.market, self.who[who], aid, side, shares, cents,
                        0 if filled else shares, "filled" if filled else "open", at, at if filled else None)

    def house(self, who, aid, n, at):
        """who buys (n > 0) or sells n shares with the market maker, at his SQL price."""
        k, side = abs(n), "buy" if n > 0 else "sell"
        held = self.one("select private.held(%s, %s)", self.market, aid)
        fv, step, mm = self.c.execute("select a.fair_value, a.step_shares, k.mm from public.athletes a, public.markets k"
                                      " where a.id = %s and k.id = %s", [aid, self.market]).fetchone()
        fn = "mm_buy_cost_cents" if n > 0 else "mm_sell_proceeds_cents"
        cents = self.one(f"select private.{fn}(%s, %s, %s, %s, %s)", fv, held, k, step, Jsonb(mm))
        o = self.order(who, aid, side, k, -(-cents // k) if n > 0 else cents // k, at, True)
        self.c.execute(f"insert into public.trades (market_id, athlete_id, at, {side}er_id, shares, cents, "
                       f"{side}_order_id, mm_fair_value, mm_held_before) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                       [self.market, aid, at, self.who[who], k, cents, o, fv, held])

    def between(self, seller, buyer, aid, n, at):
        """A trade between two friends, the way it goes while the market maker is out."""
        price = round(self.one("select fair_value from public.athletes where id = %s", aid) * 100)
        s, b = (self.order(w, aid, d, n, price, at, True) for w, d in ((seller, "sell"), (buyer, "buy")))
        self.c.execute("insert into public.trades (market_id, athlete_id, at, buyer_id, seller_id, shares, cents,"
                       " buy_order_id, sell_order_id) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                       [self.market, aid, at, self.who[buyer], self.who[seller], n, n * price, b, s])

    def place(self, who, aid, side, kind, n, cents=None, preview=False):
        return self._as("authenticated", "select public.place_order(%s, %s, %s, %s, %s, %s, %s)",
                        [self.market, aid, side, kind, n, cents, preview], user=self.users[who])[0][0]

    def by_id(self, table):
        return {r["id"]: r for r in self.select(table)}

    athletes = property(lambda s: s.by_id("athletes"))
    games = property(lambda s: s.by_id("games"))
    seasons = property(lambda s: s.by_id("seasons"))
    status = property(lambda s: {r["season_id"]: r for r in s.select("robot_status")})

    @property
    def dividends(self):
        names = {m: w for w, m in self.who.items()}
        return [{**d, "member_id": names[d["member_id"]]} for d in self.select("dividends")]

    def indexes(self, season):
        groups = self.by_id("index_groups")
        return [{**a, "teams": groups[a["index_group"]]["teams"]} for a in self.athletes.values() if a["index_group"]]

    def out(self, aid, at):
        return self.one("select private.mm_out(%s, %s::timestamptz)", aid, at) is not None

    def cash(self):
        return {w: self.one("select private.cash(%s)", m) for w, m in self.who.items()}


class SqlStory(T.Story):
    def __init__(self, broken=True, template="base"):
        with mock.patch.object(T, "SetAsideProject", lambda: SqlProject(template)):
            super().__init__(broken=broken)

    def friends(self):
        early, tip = "2026-12-01T12:00:00Z", L.parse_utc(self.kick[self.bad])
        before, after = (L.utc_text(tip + timedelta(minutes=m)) for m in (-1, 1))
        self.utah = self.star(self.bad, "UTAH")
        self.other = self.star(T.espn_id(T.DAY, "52"), "SA")
        conf = [x for x in self.p.indexes(self.sid) if "UTAH" in x["teams"] and x["index_group"].count(":") == 1]
        self.unit = max(conf, key=lambda x: len(x["teams"]))["espn_id"]
        self.u, self.o, self.x = (f"{self.sid}:{a}" for a in (self.utah, self.other, self.unit))
        for a in (self.u, self.x):
            self.p.house("ann", a, 100, early)                  # held throughout: paid
            self.p.house("cat", a, 40, early)
            self.p.house("dan", a, 25, early)
            self.p.house("dan", a, -25, before)                 # sold a minute before tip-off: not paid
            self.p.house("bob", a, 7, before)                   # bought a minute before tip-off: paid
            self.p.between("cat", "eve", a, 40, after)          # sold a minute after tip-off: cat is paid, eve isn't
        self.p.house("ann", self.o, 30, early)
        self.after = after

    def index_dividends(self):
        return {(d["member_id"], d["game_id"]): d["cents"] for d in self.p.dividends if ":ix-" in d["athlete_id"]}


class SetAsideOnRealSql(unittest.TestCase):
    def story(self, **kw):
        s = SqlStory(**kw)
        self.addCleanup(shutil.rmtree, s.tmp, True)
        self.addCleanup(s.p.c.close)
        return s

    def ok(self, s, *days, code=0, hour=14):
        """Runs of the robot. Code 0 also means check_league found nothing wrong."""
        for d in days:
            self.assertEqual(s.run(d, hour), code, "\n".join(s.log[-8:]))

    def aside(self, **kw):
        s = self.story(**kw)
        self.ok(s, "2026-12-24", code=1)
        self.assertEqual(s.p.dividends, [])
        cash, was = s.p.cash(), s.p.games
        self.assertEqual(s.set_aside(), 0)
        now = s.p.games
        self.assertEqual([g for g in now if now[g] != was[g]], [s.bad_id])                 # only the one game
        self.assertEqual({k for k in now[s.bad_id] if now[s.bad_id][k] != was[s.bad_id][k]},
                         {"set_aside_at", "set_aside_reason"})
        self.assertEqual((s.p.dividends, s.p.cash()), ([], cash))                          # and nothing paid
        self.ok(s, "2026-12-24", hour=16)
        return s

    def test_others_pay_then_later_days_then_the_late_game_once(self):
        s, clean = self.aside(), self.story(broken=False)
        self.assertEqual(s.processed(T.DAY), set(T.ALL) - {T.UTAH})
        rate = s.p.seasons[s.sid]["rate"]
        self.assertEqual(s.paid(T.espn_id(T.DAY, "52"), s.other),
                         {"ann": T.cents(30, s.points(T.espn_id(T.DAY, "52"), s.other), rate)})
        self.assertEqual(s.paid(s.bad, s.utah), {})
        # What the market maker is out of while the game waits (the day after, before anyone plays again).
        closed = {a["team"] for a in s.p.athletes.values() if s.p.out(a["id"], CLOSED)}
        self.assertEqual(closed, {"UTAH", "PHX", "INDEX"})
        self.assertTrue(all(s.p.out(x["id"], CLOSED) for x in s.p.indexes(s.sid)))
        rep = lambda: s.p.select("reports", market_id=f"eq.{s.p.market}", day=f"eq.{T.DAY}")[0]["body"]  # noqa: E731
        fv = lambda: s.p.one("select fair_value from public.fair_values where day = %s and athlete_id = %s",  # noqa: E731
                             T.DAY, s.o)
        first, first_fv = rep(), fv()
        self.assertEqual(len(first["games"]), 9)

        self.ok(s, "2026-12-26", "2026-12-27")
        for d in ("2026-12-25", "2026-12-26"):
            self.assertEqual(s.processed(d), set(T.NIGHTS[d]))
        self.assertNotIn(T.UTAH, s.processed(T.DAY))
        self.assertEqual(set(s.paid(T.espn_id("2026-12-26", T.UTAH), s.utah)), {"ann", "bob", "eve"})

        s.fix()
        before = s.p.cash()
        self.ok(s, "2026-12-28")
        pts = s.points(s.bad, s.utah)
        self.assertEqual(s.paid(s.bad, s.utah), {w: T.cents(n, pts, rate) for w, n in (("ann", 100), ("bob", 7), ("cat", 40))})
        self.assertEqual(set(s.paid(s.bad, s.unit)), {"ann", "bob", "cat"})
        paid = {w: sum(d["cents"] for d in s.p.dividends if d["game_id"] == s.bad_id and d["member_id"] == w)
                for w in before}
        self.assertEqual(s.p.cash(), {w: before[w] + paid[w] for w in before})
        self.assertEqual(s.p.status[s.sid]["last_day"], "2026-12-26")
        late, late_fv = rep(), fv()
        self.assertEqual(len(late["games"]), 10)                                           # the page for 23 Dec now
        self.assertNotEqual(late_fv, first_fv)
        shown = lambda b: sum(p["dividend_cents"] for p in b["players"])  # noqa: E731
        self.assertEqual(shown(late), shown(first) + sum(paid.values()))

        # Again, every way there is: another run, the same payload sent again, a mix, a second mark.
        rows = s.p.dividends
        self.ok(s, "2026-12-28", hour=20)
        self.assertEqual(s.p.dividends, rows)
        sent = [a for a in s.p.sent if s.bad_id in a["p"]["games"]]
        self.assertEqual(len(sent), 1)
        self.assertTrue(s.p.rpc("robot_index_day", **sent[0])["skipped"])
        nine = [a for a in s.p.sent if a["p_day"] == T.DAY and s.bad_id not in a["p"]["games"]][0]
        self.assertTrue(s.p.rpc("robot_index_day", **nine)["skipped"])
        with self.assertRaisesRegex(OnlineError, "No unprocessed game"):
            s.p.rpc("robot_set_aside", p_game=s.bad_id, p_reason="again")
        self.assertEqual(s.p.dividends, rows)

        # Against a season where ESPN was right all along.
        self.ok(clean, "2026-12-24", "2026-12-26", "2026-12-27", "2026-12-28")
        for x in (s, clean):
            self.ok(x, "2026-12-29", "2027-01-04")
        self.assertEqual(s.athlete_dividends(), clean.athlete_dividends())
        a, b = s.index_dividends(), clean.index_dividends()
        self.assertEqual(a.keys(), b.keys())
        ca, cb = s.p.cash(), clean.p.cash()
        self.assertEqual({w: ca[w] - cb[w] for w in ca},
                         {w: sum(a[k] - b[k] for k in a if k[0] == w) for w in ca})         # only index units differ
        diff = {k[1].split(":")[1] + " " + k[0]: a[k] - b[k] for k in sorted(a) if a[k] != b[k]}
        fa, fb = s.p.athletes, clean.p.athletes
        off = {i: abs(fa[i]["fair_value"] - fb[i]["fair_value"]) for i in fa}
        self.assertLess(max(v for i, v in off.items() if ":ix-" not in i), 1e-9)
        for x in (s, clean):
            self.assertEqual(x.p.rpc("check_league", p_market=x.p.market), [])
        print(f"\n  late game paid {paid} cents (athlete {s.paid(s.bad, s.utah)}, units {s.paid(s.bad, s.unit)})"
              f"\n  total cash {sum(ca.values())} against {sum(cb.values())} cents; dividends "
              f"{sum(d['cents'] for d in s.p.dividends)} against {sum(d['cents'] for d in clean.p.dividends)}"
              f"\n  unit dividends that differ, in cents: {diff}"
              f"\n  largest gap in an index's value: ${max(v for i, v in off.items() if ':ix-' in i):.4f}"
              f"\n  23 Dec report: {len(first['games'])} games and {shown(first)} cents, then {len(late['games'])} and "
              f"{shown(late)}; that day's stored fair value of {s.other}: {first_fv:.4f}, then {late_fv:.4f}")

    def test_two_robots_at_once_pay_the_late_game_once(self):
        s = self.aside()
        self.ok(s, "2026-12-27")
        s.fix()
        real, hold = s.p.rpc, {}

        def stop(name, **a):                                    # catch the late day's payload instead of sending it
            if name == "robot_index_day":
                hold.update(a)
                raise OnlineError("caught")
            return real(name, **a)
        with mock.patch.object(s.p, "rpc", stop):
            self.ok(s, "2026-12-28", code=1)
        self.assertEqual(hold["p"]["games"], [s.bad_id])
        n, got, gate = len(s.p.dividends), [], threading.Barrier(2)

        def send():
            with connect(s.p.name) as c:
                gate.wait()
                got.append(real("robot_index_day", _conn=c, **hold))
        ts = [threading.Thread(target=send) for _ in range(2)]
        [t.start() for t in ts], [t.join(60) for t in ts]
        self.assertEqual(sorted(bool(g.get("skipped")) for g in got), [False, True])
        self.assertEqual(len(s.p.dividends), n + 6)

    def test_a_wrong_or_mixed_payload_changes_nothing(self):
        s = self.aside()
        self.ok(s, "2026-12-27")
        s.fix()
        real = s.p.rpc
        state = lambda: (s.p.cash(), s.p.dividends, s.p.games, s.p.select("payouts"), s.p.athletes)  # noqa: E731
        seen = []

        def bend(name, **a):
            if name == "robot_index_day" and not seen:
                was = state()
                for change, says in ((lambda p: p["games"].append(f"{s.sid}:{T.espn_id(T.DAY, '52')}"), "already processed"),
                                     (lambda p: p["dividends"].pop(), "holder not paid"),
                                     (lambda p: p["index_weights"].pop(), "Index arithmetic")):
                    p = T.copy.deepcopy(a["p"])
                    change(p)
                    with self.assertRaisesRegex(OnlineError, says):
                        real(name, **{**a, "p": p})
                    self.assertEqual(state(), was)
                    seen.append(says)
            return real(name, **a)
        with mock.patch.object(s.p, "rpc", bend):
            self.ok(s, "2026-12-28")
        self.assertEqual(len(seen), 3)
        self.assertIn(T.UTAH, s.processed(T.DAY))

    def test_trading_and_waiting_orders_while_it_is_unpaid(self):
        """Buys left waiting during the games: they fill when the market maker is back, so UTAH's and the index's only
        after the late game is paid. Every other game is paid first, so the day this test runs on doesn't matter."""
        s = self.story()
        ids = {a: s.p.order("dan", a, "buy", 5, round(s.p.athletes[a]["fair_value"] * 300), s.after, False)
               for a in (s.u, s.o, s.x)}
        self.ok(s, "2026-12-24", code=1)
        s.set_aside()
        self.ok(s, "2026-12-24", hour=16)
        self.ok(s, *DAYS)
        status = lambda: {a: s.p.one("select status from public.orders where id = %s", i) for a, i in ids.items()}  # noqa: E731
        self.assertEqual(status(), {s.u: "open", s.o: "filled", s.x: "open"})
        look = lambda a: s.p.place("bob", a, "buy", "market", 3, preview=True)  # noqa: E731
        self.assertEqual([(look(a)["filled"], look(a)["market_maker_out"]) for a in (s.u, s.x, s.o)],
                         [(0, True), (0, True), (3, False)])
        # Friends can still trade UTAH with each other, and that doesn't move the late game's money.
        price = round(s.p.athletes[s.u]["fair_value"] * 400)                      # above dan's waiting buy
        s.p.place("ann", s.u, "sell", "limit", 10, price)
        self.assertEqual(s.p.place("bob", s.u, "buy", "limit", 10, price)["from_players"], 10)
        s.fix()
        self.ok(s, "2027-01-03", hour=20)
        rate, pts = s.p.seasons[s.sid]["rate"], s.points(s.bad, s.utah)
        self.assertEqual(s.paid(s.bad, s.utah), {w: T.cents(n, pts, rate) for w, n in (("ann", 100), ("bob", 7), ("cat", 40))})
        self.assertEqual(set(status().values()), {"filled"})
        self.assertEqual([look(a)["filled"] for a in (s.u, s.x, s.o)], [3, 3, 3])

    # ---- The day's report (db/migrations/018)

    def report(self, s, day=T.DAY):
        r, = s.p.select("reports", market_id=f"eq.{s.p.market}", day=f"eq.{day}")
        return r

    def reports(self, s):
        """Every league's reports (the universal market has them too)."""
        return sorted(s.p.select("reports"), key=lambda r: (r["market_id"], r["day"]))

    def both(self):
        """The same story with and without 018: on-time report, late report, and the story, for each."""
        out = {}
        for template in ("before", "base"):
            s = self.aside(template=template)
            first = self.report(s)
            self.ok(s, "2026-12-26", "2026-12-27")
            s.fix()
            self.ok(s, "2026-12-28")
            out[template] = (s, first, self.report(s))
        return out

    def money(self, s):
        """Everything paid, held and priced, by name (ids of members are made afresh for each story)."""
        key = lambda d: (d["game_id"], d["athlete_id"], d["member_id"], d["shares"], d["cents"])  # noqa: E731
        return {"dividends": sorted(key(d) for d in s.p.dividends), "cash": s.p.cash(),
                "payouts": sorted((p["game_id"], p["athlete_id"], p["per_share"]) for p in s.p.select("payouts")),
                "prices": {i: a["fair_value"] for i, a in s.p.athletes.items()},
                "stored prices": sorted((f["day"], f["athlete_id"], f["fair_value"]) for f in s.p.select("fair_values")),
                "groups": sorted((g["name"], g["multiplier"]) for g in s.p.select("groups")),
                "paid games": sorted(i for i, g in s.p.games.items() if g["processed_at"])}

    def test_the_late_game_joins_its_days_report(self):
        got = self.both()
        s, first, late = got["before"]
        utah = f"UTAH at {s.p.games[s.bad_id]['home']}" if s.p.games[s.bad_id]["away"] == "UTAH" else \
            f"{s.p.games[s.bad_id]['away']} at UTAH"
        self.assertEqual((len(first["body"]["games"]), late["body"]["games"]), (9, [utah]))       # the fault
        self.assertEqual({t["game"] for t in late["body"]["top_dividends"]}, {utah})

        s, first, late = got["base"]
        a, b, alone = first["body"], late["body"], got["before"][2]["body"]
        self.assertEqual(b["games"], sorted(a["games"] + [utah]))
        paid = lambda who, late_too=True: sum(d["cents"] for d in s.p.dividends if d["member_id"] == who  # noqa: E731
                                              and s.p.games[d["game_id"]]["day"] == T.DAY
                                              and (late_too or d["game_id"] != s.bad_id))
        for body, late_too in ((a, False), (b, True)):
            self.assertEqual({p["display_name"]: p["dividend_cents"] for p in body["players"]},
                             {w: paid(w, late_too) for w in s.p.who})
        self.assertGreater(paid("ann"), paid("ann", False))
        self.assertGreater(paid("ann", False), 0)
        both = a["top_dividends"] + alone["top_dividends"]
        self.assertEqual([t["per_share"] for t in b["top_dividends"]],
                         sorted((t["per_share"] for t in both), reverse=True)[:10])
        for k, sign in (("gainers", -1), ("losers", 1)):
            moves = [m["change"] for m in b[k]]
            self.assertEqual(moves, sorted(moves, key=lambda x: sign * x))
            self.assertLessEqual(len(moves), 5)
            self.assertEqual(len({m["ticker"] for m in b[k]}), len(moves))
            self.assertEqual(moves[0], (max if sign < 0 else min)(m["change"] for m in a[k] + alone[k]))
        ix = lambda body: {x["ticker"]: x for x in body["indexes"]}  # noqa: E731
        self.assertEqual(ix(b).keys(), ix(a).keys())
        for t, x in ix(b).items():
            self.assertEqual((x["nav_before"], x["nav"]), (ix(a)[t]["nav_before"], ix(a)[t]["nav"]))
            self.assertAlmostEqual(x["dividend_per_unit"],
                                   ix(a)[t]["dividend_per_unit"] + ix(alone)[t]["dividend_per_unit"], 12)
        self.assertEqual(b.keys(), a.keys())

        # Not a cent, price or holder differs from the same story without 018.
        self.assertEqual(self.money(s), self.money(got["before"][0]))
        self.assertEqual(s.p.rpc("check_league", p_market=s.p.market), [])

        # A second run, and the same payload again, change no report.
        rows = self.reports(s)
        self.ok(s, "2026-12-28", hour=20)
        for sent in list(s.p.sent):
            self.assertTrue(s.p.rpc("robot_index_day", **sent)["skipped"])
        self.assertEqual(self.reports(s), rows)

    def test_the_weeks_dividends_on_the_page(self):
        """The real report screen, from the stored reports: before 018 the week is short; with it, all that was paid."""
        if not os.path.exists(W.JSC):
            self.skipTest("needs JavaScriptCore (macOS)")
        for template, (s, _, _) in self.both().items():
            reports = sorted(s.p.select("reports", market_id=f"eq.{s.p.market}"), key=lambda r: r["day"], reverse=True)
            self.assertEqual([r["day"] for r in reports], ["2026-12-26", "2026-12-25", T.DAY])     # one game week
            for who in ("ann", "bob", "cat"):
                text = W.screen({"reports": reports}, report=True, rpc={
                    "my_account": {"member_id": s.p.who[who], "holdings": []}})["view"]
                week = sum(d["cents"] for d in s.p.dividends if d["member_id"] == who)
                day = sum(d["cents"] for d in s.p.dividends if d["member_id"] == who
                          and s.p.games[d["game_id"]]["day"] == T.DAY and d["game_id"] != s.bad_id)
                shown = week if template == "base" else week - day
                self.assertIn(f"Dividends paid to you this week ${shown / 100:,.2f} ", text)
            self.assertGreater(sum(p["dividend_cents"] for p in self.report(s)["body"]["players"]), 0)

    def test_a_day_with_nothing_set_aside_is_untouched(self):
        a, b = (self.story(broken=False, template=t) for t in ("before", "base"))
        for s in (a, b):
            self.ok(s, "2026-12-24", "2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29", "2027-01-04")
        self.assertEqual(self.money(a), self.money(b))
        plain = lambda s: [(r["day"], {**r["body"], "made_at": None, "players": [  # noqa: E731
            {**p, "member_id": None} for p in r["body"]["players"]]}) for r in
                           s.p.select("reports", order="day", market_id=f"eq.{s.p.market}")]
        self.assertEqual(plain(a), plain(b))
        self.assertEqual(len(plain(b)), len(T.NIGHTS))

    def test_gainers_and_losers_keep_the_reports_own_measure(self):
        """Ranked by total return in a present-value report (pricing "pv"), by price change in any other, as
        engine/nightly.py ranks them. The late run's label decides when the two writes differ."""
        s = self.aside()
        body = self.report(s)["body"]
        row = lambda t, change, total=None: {"ticker": t, "name": t, "before": 50, "after": 50 * (1 + change),  # noqa: E731
                                             "change": change, **({} if total is None else {"total": total})}
        day = lambda label, gain, lose: {**{k: v for k, v in body.items() if k != "pricing"},  # noqa: E731
                                         **({"pricing": label} if label else {}), "gainers": gain, "losers": lose}

        def merged(first, late):
            q = "update public.reports set body = %s, made_at = %s::timestamptz where market_id = %s and day = %s"
            at = s.p.one("select made_at from public.reports where market_id = %s and day = %s", s.p.market, T.DAY)
            s.p.c.execute(q, [Jsonb(first), at, s.p.market, T.DAY])                 # same made_at: stored as given
            s.p.c.execute(q, [Jsonb(late), at + timedelta(hours=1), s.p.market, T.DAY])
            got = self.report(s)["body"]
            return got.get("pricing"), [m["ticker"] for m in got["gainers"]], [m["ticker"] for m in got["losers"]]

        # A: price down, total up. B: price up most. C is in both, better in the late one by total, by price in the first.
        first = [row("B", .05, .06), row("C", .03, .035), row("A", -.01, .02)], [row("X", -.02, -.015), row("Y", -.04, -.01)]
        late = [row("D", .01, .09), row("C", .02, .07)], [row("Z", -.01, -.03)]
        self.assertEqual(merged(day("pv", *first), day("pv", *late)), ("pv", ["D", "C", "B", "A"], ["Z", "X", "Y"]))
        self.assertEqual([m["total"] for m in self.report(s)["body"]["gainers"]], [.09, .07, .06, .02])

        first, late = (first[0][:2], first[1]), (late[0], late[1])
        for label in ("yield", None):                                          # None: a robot from before 016
            self.assertEqual(merged(day(label, *first), day(label, *late)), (label, ["B", "C", "D"], ["Y", "X", "Z"]))
        old = [row("B", .05), row("C", .03)], [row("Y", -.04)]                 # that robot's lines have no total
        self.assertEqual(merged(day(None, *old), day(None, [row("D", .01)], [])), (None, ["B", "C", "D"], ["Y"]))

        # The two writes differ: the late run's label, and its measure for every line.
        self.assertEqual(merged(day(None, *old), day("pv", *late)), ("pv", ["D", "C", "B"], ["Y", "Z"]))
        self.assertEqual(merged(day("pv", [row("A", -.01, .02)], [row("W", .01, -.02)]), day("yield", *late)),
                         ("yield", ["C", "D"], ["Z"]))

    def test_two_late_writes_and_a_correction_by_hand(self):
        """Two more writes for the day (stand-ins for two late games) both join; a body changed by hand stays as given."""
        s = self.aside()
        r = self.report(s)
        fake = {**r["body"], "games": ["AAA at BBB"], "overnight_fills": [{"n": 1}], "group_checks": [{"group": "G"}]}
        put = lambda body, at: s.p.c.execute("update public.reports set body = %s, made_at = %s::timestamptz "  # noqa: E731
                                             "where market_id = %s and day = %s", [Jsonb(body), at, s.p.market, T.DAY])
        put(fake, "2027-01-01T00:00:00Z")
        put({**fake, "games": ["CCC at DDD"], "overnight_fills": [{"n": 2}]}, "2027-01-02T00:00:00Z")
        got = self.report(s)["body"]
        self.assertEqual(got["games"], sorted(r["body"]["games"] + ["AAA at BBB", "CCC at DDD"]))
        self.assertEqual(got["overnight_fills"], r["body"]["overnight_fills"] + [{"n": 1}, {"n": 2}])
        self.assertEqual(got["players"], r["body"]["players"])                 # from the money rows, so never doubled
        put(r["body"], "2027-01-02T00:00:00Z")                                  # same made_at: a correction by hand
        self.assertEqual(self.report(s)["body"], r["body"])


if __name__ == "__main__":
    unittest.main()
