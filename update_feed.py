#!/usr/bin/env python3
"""Pulls NFL scores and box scores from ESPN's public (unofficial) JSON feed and
writes live.json in the format index.html reads. No API key. Standard library only.
Run it by hand (python3 update_feed.py) or on a schedule (see .github/workflows/update.yml)."""
import json, sys, time, urllib.request, urllib.error, datetime as dt
from zoneinfo import ZoneInfo

BASE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
OUT = "live.json"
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

def build_game(ev):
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
    g["note"] = "Scoring plays only."
    return g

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
    sb = {"events": events}
    games = [g for g in (build_game(ev) for ev in sb.get("events", [])) if g]
    games.sort(key=lambda g: (g["st"] != "L", g["t"]), reverse=False)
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

if __name__ == "__main__":
    main()
