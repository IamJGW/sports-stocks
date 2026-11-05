"""Which adapter and which game weeks go with a season id ('nfl-2026', 'nba-2027', 'nhl-2027')."""
from . import espn_nba, espn_nfl, espn_nhl

NFL_WEEKS = range(1, 19)


def for_season(season_id):
    """(adapter module, weeks to sync) for an online season id. The adapter's season must match the id's year."""
    sport, _, year = season_id.partition("-")
    feed, weeks = {"nfl": (espn_nfl, NFL_WEEKS), "nba": (espn_nba, espn_nba.WEEKS),
                   "nhl": (espn_nhl, espn_nhl.WEEKS)}.get(sport, (None, None))
    if feed is None:
        raise ValueError(f"No data adapter for season {season_id!r}.")
    if str(feed.SEASON) != year:
        raise ValueError(f"Season {season_id!r} needs the {year} feed, but {feed.__name__} reads {feed.SEASON}.")
    return feed, weeks
