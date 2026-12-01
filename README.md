# NFL Rankings Tool (self-hosted)

A static website. `index.html` is the whole app. `live.json` holds the latest scores, and
`update_feed.py` refreshes it from ESPN's public feed. No Claude and no API key is needed.

## Put it online for free (GitHub Pages)
1. Create a GitHub account and a new public repository.
2. Upload everything in this folder, including the `.github` folder, to the repository.
3. Repository Settings > Pages > Deploy from branch > `main` / root. Your site appears at
   `https://YOURNAME.github.io/REPONAME/`.
4. Repository Settings > Actions > General > Workflow permissions: choose "Read and write".
5. Open the Actions tab and run "Update scores" once. After that it runs about every 5 minutes.

## Notes
- The page re-reads `live.json` when you press Update scores, so scores update
  about as often as `live.json` changes (every ~5 minutes on GitHub).
- ESPN's feed is unofficial and can change. If scores stop updating, open the Actions tab and
  read the error.
- Upcoming-game win percentages, schedules, rosters and key players are baked into index.html
  and do not refresh automatically.
- You can also run `python3 update_feed.py` yourself, any time, from this folder.
- Player stats: the updater also builds `players_cache.json` (every finished game's player box score) and
  `season.json` (season totals). The first run after setup walks the whole season, so it takes longer.
- The Update scores button fetches live scores straight from ESPN in your browser each time you press it. If ESPN can't be reached it falls back to `live.json`, which GitHub refreshes about every 30 minutes.
