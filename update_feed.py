#!/usr/bin/env python3
"""Pulls NFL scores and box scores from ESPN's public (unofficial) JSON feed and
writes live.json in the format index.html reads. No API key. Standard library only.
Run it by hand (python3 update_feed.py) or on a schedule (see .github/workflows/update.yml)."""
import json, os, re, sys, time, urllib.request, urllib.error, datetime as dt
from zoneinfo import ZoneInfo

BASE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
OUT = "live.json"
CACHE = "players_cache.json"   # per-game player stats of finished games (grows through the season)
ARCHIVE_OUT = "archive.json"  # every finished game with full box score + player stats
INJ_OUT = "injuries.json"      # current injury report for every team
SEASON_OUT = "season.json"    # season totals built from the cache
CATS = ["passing", "rushing", "receiving", "defensive", "interceptions", "kicking", "punting"]
MAXL = {"LONG", "LNG"}                        # season value = max
DROPL = {"AVG", "Y/A", "YPC", "RTG", "QBR", "PCT", "YPR", "ADJ QBR", "NET AVG"}   # not additive: shown in games only
CT = ZoneInfo("America/Chicago")

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (nfl-rankings-tool)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.load(r)

def num(x, default=0):
    try:
        return int(float(str(x).split()[0]))
    except Exception:
        return default

def flt(x, default=0.0):
    try:
        return float(str(x))
    except Exception:
        return default

def iso(s):
    s = s.replace("Z", "+00:00")
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def stats_of(team_block, opp_block):
    s = {x.get("name"): x.get("displayValue", "") for x in team_block.get("statistics", [])}
    o = {x.get("name"): x.get("displayValue", "") for x in opp_block.get("statistics", [])}
    def pair(v, i):
        parts = str(v).replace("/", "-").split("-")
        return num(parts[i]) if len(parts) > i else 0
    return {
        "yds": num(s.get("totalYards")), "pas": num(s.get("netPassingYards")),
        "rus": num(s.get("rushingYards")), "fd": num(s.get("firstDowns")),
        "to": num(s.get("turnovers")), "pen": pair(s.get("totalPenaltiesYards", ""), 1),
        "sck": pair(o.get("sacksYardsLost", ""), 0),  # sacks made = opponent's sacks taken
        "poss": s.get("possessionTime", "0:00"), "ypp": flt(s.get("yardsPerPlay")),
    }


def parse_players(sm, home_abbr, away_abbr):
    """boxscore.players -> ({cat: labels}, {abbr: {cat: {id: [name,pos,[stats]]}}}). Never raises."""
    labels, teams = {}, {}
    try:
        for tb in sm.get("boxscore", {}).get("players", []):
            ab = tb.get("team", {}).get("abbreviation", "")
            out = teams.setdefault(ab, {})
            for cat in tb.get("statistics", []):
                name = cat.get("name")
                if name not in CATS:
                    continue
                labels.setdefault(name, list(cat.get("labels", [])))
                rows = out.setdefault(name, {})
                for a in cat.get("athletes", []):
                    ath = a.get("athlete", {})
                    pid = str(ath.get("id") or ath.get("displayName"))
                    rows[pid] = [ath.get("displayName", "?"), (ath.get("position") or {}).get("abbreviation", ""), [str(x) for x in a.get("stats", [])]]
    except Exception as e:
        print("player parse failed:", e, file=sys.stderr)
    return labels, teams

PAIR = re.compile(r"^(-?\d+(?:\.\d+)?)([/-])(\d+(?:\.\d+)?)$")
def fnum(x):
    try:
        return float(x)
    except Exception:
        return None

def fmt(v):
    return int(v) if abs(v - round(v)) < 1e-9 else round(v, 1)

def build_season(cache):
    """Add up every cached final into per-team, per-category season totals."""
    acc = {}   # team -> cat -> pid -> {"n","p","gp","v":[...]}
    labels = {}
    for ev in cache.values():
        for team, cats in ev.get("t", {}).items():
            seen = set()
            for cat, rows in cats.items():
                labs = ev["L"].get(cat, [])
                labels.setdefault(cat, labs)
                for pid, (name, pos, stats) in rows.items():
                    r = acc.setdefault(team, {}).setdefault(cat, {}).setdefault(pid, {"n": name, "p": pos, "gp": set(), "v": [None] * len(labs)})
                    r["gp"].add(ev["id"]); r["p"] = pos or r["p"]
                    for i, lab in enumerate(labs):
                        if i >= len(stats) or lab in DROPL:
                            continue
                        x = stats[i]; cur = r["v"][i]
                        m = PAIR.match(x)
                        if m and lab not in MAXL:
                            a, sep, b = float(m.group(1)), m.group(2), float(m.group(3))
                            r["v"][i] = [cur[0] + a, sep, cur[2] + b] if cur else [a, sep, b]
                        else:
                            n = fnum(x)
                            if n is None:
                                continue
                            r["v"][i] = max(cur or 0, n) if lab in MAXL else (cur or 0) + n
    out = {}
    for team, cats in acc.items():
        for cat, rows in cats.items():
            labs = labels[cat]
            keep = [i for i, l in enumerate(labs) if l not in DROPL]
            lst = []
            for r in rows.values():
                vals = []
                for i in keep:
                    v = r["v"][i]
                    vals.append(None if v is None else ("%s%s%s" % (fmt(v[0]), v[1], fmt(v[2])) if isinstance(v, list) else fmt(v)))
                lst.append([r["n"], r["p"], len(r["gp"]), vals])
            out.setdefault(team, {})[cat] = {"L": [labs[i] for i in keep], "r": lst}
    return out

def build_game(ev, cache=None):
    comp = ev["competitions"][0]
    home = next(c for c in comp["competitors"] if c["homeAway"] == "home")
    away = next(c for c in comp["competitors"] if c["homeAway"] == "away")
    state = ev["status"]["type"]["state"]          # pre | in | post
    if state == "pre":
        return None
    name = ev["status"]["type"].get("name", "")
    period = ev["status"].get("period", 0)
    g = {
        "h": home["team"]["displayName"], "a": away["team"]["displayName"],
        "sh": num(home.get("score")), "sa": num(away.get("score")),
        "st": "F" if state == "post" else "L",
        "t": iso(ev["date"]),
    }
    if state == "post":
        g["q"], g["clk"] = "Final", ""
    elif name == "STATUS_HALFTIME":
        g["q"], g["clk"] = "Halftime", ""
    else:
        g["q"] = ("Q%d" % period) if period <= 4 else "OT"
        g["clk"] = ev["status"].get("displayClock", "")
    def lines(c):
        v = [int(x.get("value", 0)) for x in c.get("linescores", [])]
        return (v + [None] * 4)[:max(4, len(v))] if state == "post" else (v + [None] * 4)[:4]
    hq, aq = lines(home), lines(away)
    g["per"] = ["Q%d" % (i + 1) if i < 4 else "OT" for i in range(len(hq))]
    g["hq"], g["aq"] = hq, aq
    sm = None
    try:
        sm = get("%s/summary?event=%s" % (BASE, ev["id"]))
        teams = sm.get("boxscore", {}).get("teams", [])
        th = next(t for t in teams if t.get("homeAway") == "home")
        ta = next(t for t in teams if t.get("homeAway") == "away")
        g["ht"], g["at"] = stats_of(th, ta), stats_of(ta, th)
        ha, aa = home["team"]["abbreviation"], away["team"]["abbreviation"]
        plays = []
        for p in sm.get("scoringPlays", []):
            per = p.get("period", {}).get("number", 0)
            q = ("Q%d" % per) if per <= 4 else "OT"
            clk = p.get("clock", {}).get("displayValue", "")
            plays.append("%s %s: %s (%s %s-%s %s)" % (q, clk, p.get("text", "").strip(), ha, p.get("homeScore", 0), p.get("awayScore", 0), aa))
        g["plays"] = plays
    except Exception as e:
        print("summary failed for", ev.get("id"), e, file=sys.stderr)
        g["ht"] = g["at"] = {"yds": 0, "pas": 0, "rus": 0, "fd": 0, "to": 0, "pen": 0, "sck": 0, "poss": "0:00", "ypp": 0}
        g["plays"] = []
    box_ok = False
    if sm is not None:
        ha, aa = home["team"]["abbreviation"], away["team"]["abbreviation"]
        labs, tms = parse_players(sm, ha, aa)
        box_ok = bool([t for t in sm.get("boxscore", {}).get("teams", []) if t.get("homeAway") == "home"])
        if labs:
            conv = lambda t: {c: [v for v in rows.values()] for c, rows in tms.get(t, {}).items()}
            g["pl"] = {"L": labs, "h": conv(ha), "a": conv(aa)}
        if state == "post" and cache is not None and (labs or box_ok):
            cache[ev["id"]] = {"id": ev["id"], "d": g["t"], "L": labs,
                               "t": {home["team"]["displayName"]: tms.get(ha, {}), away["team"]["displayName"]: tms.get(aa, {})}}
            if box_ok:   # keep the full box score so every finished game can be opened later
                keep = ("h", "a", "sh", "sa", "st", "q", "clk", "t", "per", "hq", "aq", "ht", "at", "plays")
                cache[ev["id"]]["g"] = {k: g[k] for k in keep if k in g}
                cache[ev["id"]]["g"]["note"] = "Scoring plays only."
    g["note"] = "Scoring plays only."
    return g

def build_archive(cache):
    out = []
    for e in cache.values():
        g = e.get("g")
        if not g:
            continue
        g = dict(g)
        if e.get("L"):
            conv = lambda tn: {c: list(rows.values()) for c, rows in e["t"].get(tn, {}).items()}
            g["pl"] = {"L": e["L"], "h": conv(g["h"]), "a": conv(g["a"])}
        out.append(g)
    out.sort(key=lambda g: g["t"])
    return out

def save_injuries():
    """Current injury report (status per player) so the playoff odds can account for injured starters."""
    try:
        data = get("%s/injuries" % BASE)
    except Exception as e:
        print("injuries failed:", e, file=sys.stderr); return
    teams = {}
    for t in data.get("injuries", []):
        lst = []
        for i in t.get("injuries", []):
            a = i.get("athlete", {})
            lst.append([a.get("displayName", "?"), (a.get("position") or {}).get("abbreviation", ""), i.get("status", "")])
        teams[t.get("displayName", "?")] = lst
    if not teams:
        print("no injuries returned", file=sys.stderr); return
    try:
        if json.load(open(INJ_OUT)).get("teams") == teams:
            return
    except Exception:
        pass
    now = dt.datetime.now(dt.timezone.utc)
    json.dump({"asof": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "teams": teams}, open(INJ_OUT, "w"), separators=(",", ":"), ensure_ascii=False)
    print("injuries saved for %d teams" % len(teams))

def main():
    today = dt.datetime.now(dt.timezone.utc)
    a = (today - dt.timedelta(days=4)).strftime("%Y%m%d")
    b = (today + dt.timedelta(days=1)).strftime("%Y%m%d")
    events, seen = [], set()
    def add(url):
        try:
            data = get(url)
        except urllib.error.HTTPError as e:
            print("request failed:", url, e.code, e.read()[:200], file=sys.stderr); return False
        except Exception as e:
            print("request failed:", url, e, file=sys.stderr); return False
        for ev in data.get("events", []):
            if ev["id"] not in seen:
                seen.add(ev["id"]); events.append(ev)
        return True
    # try a date range first, then the plain scoreboard, then one request per day
    if not add("%s/scoreboard?dates=%s-%s" % (BASE, a, b)):
        add("%s/scoreboard" % BASE)
        for i in range(-4, 2):
            add("%s/scoreboard?dates=%s" % (BASE, (today + dt.timedelta(days=i)).strftime("%Y%m%d")))
    if not events:
        print("no games returned from ESPN", file=sys.stderr); sys.exit(1)
    try:
        cache = json.load(open(CACHE))
    except Exception:
        cache = {}
    before = json.dumps(cache, sort_keys=True)
    save_injuries()
    games = [g for g in (build_game(ev, cache) for ev in events) if g]
    # backfill the rest of the season (finished games not seen yet) for season totals
    try:
        backfill(cache, today)
    except Exception as e:
        print("backfill failed:", e, file=sys.stderr)
    if json.dumps(cache, sort_keys=True) != before:
        json.dump(cache, open(CACHE, "w"), separators=(",", ":"), ensure_ascii=False)
        season = build_season(cache)
        json.dump({"games": len(cache), "teams": season}, open(SEASON_OUT, "w"), separators=(",", ":"), ensure_ascii=False)
        arch = build_archive(cache)
        json.dump({"games": arch}, open(ARCHIVE_OUT, "w"), separators=(",", ":"), ensure_ascii=False)
        print("season stats from %d finished games; archive has %d box scores" % (len(cache), len(arch)))
    if not os.path.exists(ARCHIVE_OUT) and cache:
        json.dump({"games": build_archive(cache)}, open(ARCHIVE_OUT, "w"), separators=(",", ":"), ensure_ascii=False)
    games.sort(key=lambda g: (0 if g["st"] == "L" else 1, -dt.datetime.fromisoformat(g["t"].replace("Z", "+00:00")).timestamp()))
    now = dt.datetime.now(dt.timezone.utc)
    out = {"v": int(now.timestamp()),
           "asof": now.astimezone(CT).strftime("%a %b %-d, %-I:%M %p CT"),
           "asofIso": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "games": games}
    try:
        old = json.load(open(OUT))
        if old.get("games") == games:
            print("no change"); return
    except Exception:
        pass
    json.dump(out, open(OUT, "w"), separators=(",", ":"), ensure_ascii=False)
    print("wrote %s with %d games" % (OUT, len(games)))

def backfill(cache, today):
    """Walk regular-season weeks 1-18 and save the box score + player stats of every finished game."""
    added = 0
    for wk in range(1, 19):
        try:
            data = get("%s/scoreboard?seasontype=2&week=%d" % (BASE, wk))
        except Exception as e:
            print("week %d failed: %s" % (wk, e), file=sys.stderr); continue
        for ev in data.get("events", []):
            if ev["status"]["type"]["state"] != "post":
                continue
            if ev["id"] in cache and "g" in cache[ev["id"]]:
                continue
            try:
                build_game(ev, cache)
                added += 1
            except Exception as e:
                print("backfill game %s failed: %s" % (ev.get("id"), e), file=sys.stderr)
            time.sleep(0.15)
    print("backfill added %d games" % added)

if __name__ == "__main__":
    main()
