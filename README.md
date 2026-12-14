# G20 Tracker

A read-only web tracker of the UK's 2027 G20 presidency, built as a companion
to the Burnham Tracker. It records what is being proposed and agreed on the
road to the Manchester summit (27-28 November 2027), where each development
sits in the G20's structure, and what it means for sectors of the UK economy.

## What it shows

- **The road to Manchester** - a countdown and the phases of the presidency.
- **Themes** - the UK's priorities and other G20 themes, each with a bar
  showing how much is at signal, proposal or agreed stage.
- **Sector impact** - twelve UK sectors. Select one to see the developments
  that bear on it, each marked opportunity, risk or mixed with a one-line reason.
- **Latest developments** - filterable by theme, track, sector and status.
  Flags live chances for businesses to respond ("Have your say").
- **How the presidency is organised** - Leaders' Summit, Sherpa Track, Finance
  Track, ministerial meetings and engagement groups, with their working groups.
- **Who to watch** - the key people and organisations, with source links.
- **Key dates** and a short panel on Bradshaw Advisory's G20 programme.

## How it works

Several times a day a background job:

1. pulls items from every source in `data/sources.json` (the GOV.UK search
   API, the Bank of England, CBI/B20 coverage, think tanks, the press);
2. keeps those that mention the G20 and fetches the full page text;
3. asks Claude (Haiku) whether each is substantively about the G20;
4. asks Claude (Sonnet) to write a short summary and classify it; a second
   article about the same development is attached to the existing entry
   rather than repeated;
5. stores the result in Redis.

Each page is processed once and then remembered, so running cost follows the
amount of new G20 coverage, not the number of visitors. Visitors never trigger
an API call.

## Editing the content (no code needed)

Everything editorial is a plain JSON file in `data/`:

| File | What it holds |
|------|---------------|
| `themes.json` | Themes, and which are UK priorities |
| `tracks.json` | Tracks and their working groups. Set `structure_confirmed` to `true` once the UK publishes its programme |
| `sectors.json` | The sectors in the impact panel |
| `stakeholders.json` | People and organisations in "Who to watch" |
| `dates.json` | Summit date, phases and key dates. An entry with `"public": false` is hidden |
| `sources.json` | Where the tracker looks. Set `enabled` to switch a source on or off |
| `seeds.json` | Pages read on first run so the site does not open empty |

Change a file, commit and push; Railway redeploys.

**When the official UK G20 site launches:** put its news feed address in the
first entry of `sources.json` and set `"enabled": true`.

**To hide an entry** without editing code, add its id to the `HIDDEN_IDS`
environment variable (comma-separated). Ids are in `/api/g20-data`.

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env          # add ANTHROPIC_API_KEY
LOCAL_STORE_FILE=.local_store.json python app.py     # http://localhost:8080
```

Without `REDIS_URL` it keeps data in the local file named by `LOCAL_STORE_FILE`.

## Deploy (Railway)

Runs as a second service in the same Railway project as the Burnham Tracker.

1. Push this folder to its own GitHub repository.
2. In the Railway project: **New -> GitHub Repo** and choose it.
3. Set the service's variables:
   - `ANTHROPIC_API_KEY`
   - `REDIS_URL` - the same `rediss://...` value the Burnham Tracker uses is
     fine. All keys here are prefixed `g20:` so the two do not collide.
   - `SECRET_KEY` - any long random string
4. Deploy, then generate a domain under Settings -> Networking.

The first scan starts a few seconds after boot and takes several minutes.
Keep the service on one instance: the `Procfile` runs a single worker on
purpose.

### Environment variables

| Variable | Required | Purpose |
|----------|----------|---------|
| `ANTHROPIC_API_KEY` | yes | Screening and extraction |
| `REDIS_URL` | in production | Storage. Must start `rediss://` for Upstash |
| `SECRET_KEY` | yes | Flask session key |
| `REFRESH_INTERVAL_HOURS` | no | Hours between scans (default 8) |
| `BURNHAM_TRACKER_URL` | no | Where the header link points |
| `CONTACT_EMAIL` | no | Address in the Bradshaw panel |
| `HIDDEN_IDS` | no | Entry ids to hide |
| `FILTER_MODEL`, `EXTRACT_MODEL` | no | Override the Claude models |
| `LOOKBACK_DAYS`, `BACKFILL_DAYS` | no | How far back scans look (21, and 75 on first run) |

## Notes

- X/Twitter accounts cannot be read without a paid API, so official social
  accounts are not a source. Their announcements reach the tracker through
  GOV.UK and press coverage.
- The CBI has no feed, so its B20 updates come through a Google News search
  and carry the headline only.
- The working-group list follows the standard G20 architecture until the UK
  publishes its own.
