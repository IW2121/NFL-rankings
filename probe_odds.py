"""Diagnostic: find which ESPN endpoint carries playoff chances. Prints what each candidate returns."""
import json, urllib.request, urllib.error
H = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
Y = 2026
C = [
 "https://site.web.api.espn.com/apis/fitt/v3/sports/football/nfl/powerindex?region=us&lang=en&contentorigin=espn&season=%d" % Y,
 "https://site.web.api.espn.com/apis/v2/sports/football/nfl/standings?region=us&lang=en&contentorigin=espn&season=%d&seasontype=2&type=0&level=1" % Y,
 "https://site.api.espn.com/apis/v2/sports/football/nfl/standings?season=%d" % Y,
 "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/seasons/%d/powerindex/19" % Y,
 "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/seasons/%d/types/2/teams/19/odds" % Y,
 "https://site.web.api.espn.com/apis/fitt/v3/sports/football/nfl/playoffs?season=%d" % Y,
]
for u in C:
    print("=" * 80); print(u)
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=20)
        raw = r.read()
        try:
            import gzip; raw = gzip.decompress(raw)
        except Exception:
            pass
        d = json.loads(raw)
        print("OK", type(d).__name__, list(d)[:15] if isinstance(d, dict) else len(d))
        s = json.dumps(d)
        for kw in ("playoff", "Playoff", "chance", "Chance", "wonDivision", "bye"):
            i = s.find(kw)
            if i >= 0:
                print(" found '%s' near: %s" % (kw, s[max(0, i - 150): i + 250]))
        print(" start:", s[:600])
    except urllib.error.HTTPError as e:
        print("HTTP", e.code)
    except Exception as e:
        print("ERR", e)
