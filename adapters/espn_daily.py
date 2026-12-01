"""What ESPN's NBA and NHL feeds share: games by date, grouped into game weeks, and the download cache.

The NFL has numbered weeks; the NBA and NHL play every day. The rest of the game (the nightly job, the weekly group
re-check) thinks in weeks, so these sports get weeks of seven Eastern days, Monday to Sunday, counted from the
Monday of opening week. Week 1 may be short (opening night is mid-week); a week with no games (the All-Star break)
is simply empty.

Each sport's module (espn_nba.py, espn_nhl.py) makes one DailyFeed and exposes its methods at module level, so the
nightly code can use any sport's module the way it uses espn_nfl:
    week_schedule(week, offline) -> [game]      game: {"id", "week", "kickoff" (UTC ISO), "home", "away", "final",
                                                       "status"}
    game_summary(game_id, offline) -> raw box score
    parse_game(raw) -> {"game_id", "kickoff", "final", "teams", "lines": {athlete_id: line}, "problems", "notes"}
    FeedError

Downloads are cached in data/espn_<sport>_<season>/: finished games for good (gzipped), a week's scoreboard once
every game in it is final. Checked against the real feed on 1 Dec 2026 (tests/fixtures/real_*): the date-range
request is refused, so a week is read day by day; every other field read here matched.
"""
import gzip
import json
import os
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EASTERN = ZoneInfo("America/New_York")


class FeedError(Exception):
    """The feed returned something we can't trust. Nothing should be paid from it."""


def num(text):
    """A box-score cell as a whole number ('--' and blanks are 0)."""
    text = str(text).strip()
    if text in ("", "--", "-"):
        return 0
    return int(float(text))


def made_attempted(text):
    """'8-15' -> (8, 15)."""
    text = str(text).strip()
    if text in ("", "--", "-"):
        return 0, 0
    made, _, att = text.partition("-")
    return num(made), num(att)


def minutes(text):
    """'34:12' or '34' -> minutes as a number."""
    text = str(text).strip()
    if text in ("", "--", "-"):
        return 0.0
    if ":" in text:
        m, s = text.split(":", 1)
        return int(m) + int(s) / 60
    return float(text)


def _read_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _write_gz(path, data):
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Sports Stocks prototype)"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # network hiccup: wait and retry, then give up loudly
            if attempt == 2:
                raise FeedError(f"Could not download {url}: {e}")
            time.sleep(2 + attempt * 3)


class DailyFeed:
    """One sport's feed. sport: 'nba' or 'nhl'; path: ESPN's 'basketball/nba'; season: ESPN's season year (the year
    the season ends, 2027 for 2026-27); week1: the Monday of opening week; weeks: how many game weeks;
    teams: the league's team abbreviations (a game with no known team, such as the All-Star game, is left off the
    schedule; a game with one unknown team stops the run, since a renamed team would otherwise go unpaid);
    parse: the sport's box-score reader; has_stats: True when a saved box score has player stats in it."""

    FeedError = FeedError   # so a DailyFeed can stand in wherever the nightly code expects an adapter module

    def __init__(self, sport, path, season, week1, weeks, teams, parse, has_stats):
        self.sport, self.season, self.week1, self.teams = sport, season, week1, set(teams)
        self.site = f"https://site.api.espn.com/apis/site/v2/sports/{path}"
        self.cache = os.path.join(ROOT, "data", f"espn_{sport}_{season}")
        self.weeks = range(1, weeks + 1)
        self.parse_game, self.has_player_stats = parse, has_stats

    # ---- Weeks

    def week_days(self, week):
        """The first and last Eastern date of a game week."""
        start = self.week1 + timedelta(days=7 * (week - 1))
        return start, start + timedelta(days=6)

    def week_of(self, day):
        """The game week an Eastern date (date or 'YYYY-MM-DD') falls in; may be below 1 or past the last week."""
        if isinstance(day, str):
            day = date.fromisoformat(day)
        return (day - self.week1).days // 7 + 1

    # ---- Schedule

    def _path(self, name):
        os.makedirs(self.cache, exist_ok=True)
        return os.path.join(self.cache, name)

    def week_schedule(self, week, offline=False, today=None, get=None):
        """Regular-season games of one game week. Uses the saved copy when the week is over and every game in it is
        final (or offline).

        Checked against the real feed on 1 Dec 2026: ESPN's NBA and NHL scoreboards refuse a date range
        (dates=YYYYMMDD-YYYYMMDD answers 400 "Failed to get events endpoint"), so a week is read one day at a time
        (dates=YYYYMMDD; a day's list runs on Eastern dates, so a late West Coast game is in its Eastern day). Days
        more than one day after today aren't asked for: a week still to come is read as its days arrive, so a run asks
        for at most about 8 days per sport once the past weeks are saved. today: an Eastern date (for tests)."""
        get = get or _get
        today = today or datetime.now(EASTERN).date()
        first, last = self.week_days(week)
        path = self._path(f"schedule_week{week:02d}.json.gz")
        if os.path.exists(path):
            cached = self.parse_schedule(_read_gz(path), week)
            if offline or (last < today and cached and all(g["final"] for g in cached)):
                return cached
        if offline:
            raise FeedError(f"No saved {self.sport.upper()} schedule for week {week} and offline mode is on.")
        horizon = today + timedelta(days=1)
        if first > horizon:
            return []
        leagues, events, seen = [], [], set()
        day = first
        while day <= min(last, horizon):
            raw = get(f"{self.site}/scoreboard?dates={day:%Y%m%d}")
            leagues = leagues or raw.get("leagues") or []
            for e in raw.get("events", []):
                if str(e.get("id")) not in seen:
                    seen.add(str(e.get("id")))
                    events.append(e)
            day += timedelta(days=1)
        merged = {"leagues": leagues, "events": events}
        games = self.parse_schedule(merged, week)
        _write_gz(path, merged)
        return games

    def parse_schedule(self, raw, week):
        """Games in the scoreboard whose Eastern tip-off date is in this week. A game of the wrong season stops it;
        a pre-season, play-off or All-Star game is left out (play-offs come later, like the NFL's)."""
        top = raw.get("season", {}).get("year") or (raw.get("leagues") or [{}])[0].get("season", {}).get("year")
        games = []
        for e in raw.get("events", []):
            year = e.get("season", {}).get("year", top)
            if year != self.season:
                raise FeedError(f"{self.sport.upper()} week {week}: game {e.get('id')} is from season {year}, "
                                f"not {self.season}.")
            if e.get("season", {}).get("type", 2) != 2:
                continue
            comp = e["competitions"][0]
            side = {c["homeAway"]: c["team"]["abbreviation"] for c in comp["competitors"]}
            known = {side.get("home"), side.get("away")} & self.teams
            if not known:
                continue  # an All-Star or exhibition side on both ends
            if len(known) == 1:
                raise FeedError(f"{self.sport.upper()} week {week}: game {e.get('id')} is {side.get('away')} at "
                                f"{side.get('home')}, and one of those isn't a team we know (renamed?).")
            kick = datetime.strptime(e["date"].replace("Z", "")[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
            if self.week_of(kick.astimezone(EASTERN).date()) != week:
                continue
            status = e["status"]["type"]
            games.append({"id": str(e["id"]), "week": week, "kickoff": e["date"], "home": side["home"],
                          "away": side["away"],
                          "final": bool(status.get("completed")) and status.get("name") == "STATUS_FINAL",
                          "status": status.get("name")})
        return games

    # ---- Box scores

    def game_summary(self, game_id, offline=False):
        """The raw box score of a finished game, downloaded once and then read from the cache (a saved copy without
        player stats is downloaded again unless offline)."""
        path = self._path(f"game_{game_id}.json.gz")
        if os.path.exists(path):
            raw = _read_gz(path)
            if offline or self.has_player_stats(raw):
                return raw
        if offline:
            raise FeedError(f"No saved box score for {self.sport.upper()} game {game_id} and offline mode is on.")
        raw = _get(f"{self.site}/summary?event={game_id}")
        status = raw.get("header", {}).get("competitions", [{}])[0].get("status", {}).get("type", {})
        if status.get("name") != "STATUS_FINAL":
            raise FeedError(f"{self.sport.upper()} game {game_id} is not final yet ({status.get('name')}).")
        if not self.has_player_stats(raw):
            raise FeedError(f"{self.sport.upper()} game {game_id} is final but ESPN has no player stats for it yet; "
                            "trying again next run.")
        _write_gz(path, raw)
        return raw

    def fresh_game_summary(self, game_id):
        """Download a game's box score again, ignoring the saved copy (to spot stat corrections). Not saved."""
        return _get(f"{self.site}/summary?event={game_id}")


def header(raw):
    """The parts of a box score's header every sport reads: game id, tip-off, final or not, teams and scores."""
    comp = raw["header"]["competitions"][0]
    status = comp["status"]["type"]
    scores = {c["team"]["abbreviation"]: num(c.get("score", 0)) for c in comp["competitors"]}
    return {"game_id": str(raw["header"]["id"]), "kickoff": comp["date"], "final": status.get("name") == "STATUS_FINAL",
            "detail": status.get("shortDetail") or status.get("detail") or "", "scores": scores,
            "teams": [c["team"]["abbreviation"] for c in comp["competitors"]]}


def key_index(keys, wanted, team, group, problems):
    """Where each stat sits in a box-score section: {our name: column}. A missing column is a problem, never a 0."""
    out = {}
    for ours, names in wanted.items():
        for n in names:
            if n in keys:
                out[ours] = keys.index(n)
                break
        else:
            problems.append(f"{team} {group}: no {' or '.join(names)} column in the box score")
    return out
