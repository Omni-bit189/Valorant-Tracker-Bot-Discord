# VALORANT Match Tracker Discord Bot

A Discord bot that watches the VALORANT games of server members. When a tracked
player finishes a new game, the bot posts a stats card in your chosen channel.
If several tracked members played in the same game, the bot posts one card with
all of their stats.

## Important: data source and tracker.gg

Tracker.gg does **not** offer a public VALORANT API, and its rules do not allow
third parties to use its internal endpoints. This bot does not scrape
tracker.gg.

The bot gets match data from the **HenrikDev VALORANT API** (an unofficial
community API that reads Riot game data). Every player and match in Discord
links back to tracker.gg.

The bot watches **completed games** by polling recent match history. It does not
show live in-progress game status. A game appears after it ends and the API
publishes it.

Only track players who agree to be tracked. HenrikDev requires user consent, and
Riot's rules also limit sharing player data without opt-in.

## HenrikDev webhooks and tracked users

The HenrikDev dashboard shows **Tracked Users** and **Webhook Settings**, but
these need a paid premium tier. The free key has no webhooks and no tracked
users. Tier 1 costs about US$10.99 per month and includes webhooks for 10 users
and 130 requests per minute. See <https://docs.henrikdev.xyz/general/premium>.
This bot does not use webhooks. It uses scheduled polling with the free key.

## What it does

- Adds players by Riot ID (`Name#TAG`), region, and platform.
- Changes a tracked player's Riot ID, region, platform, or linked member.
- Checks recent match history on a schedule and detects new completed games.
- Filters game modes for the whole server with a checkbox-style menu.
- Posts one embed per new game with map, mode, result, score, agent, rank,
  K/D/A, ACS, ADR, Performance Score (0–500), KAST, First Bloods,
  First Deaths, damage, headshot %, and tracker.gg links.
- Groups a game shared by several tracked members into one post.
- Adds a funny comment for extreme Performance Scores. Thresholds and custom
  per-player comments can be managed from Discord.
- Mentions a linked Discord member when their game is posted.
- Saves stats in a local SQLite database for `/track leaderboard`, which only
  counts Competitive games and medals the top three players.
- Skips existing games when a player is added, so it does not spam old results.
- Retries an announcement if sending fails.

## Commands

| Command | Who can use it | What it does |
| --- | --- | --- |
| `/track add riot_id:Name#TAG [member] [region] [platform]` | Manage Server | Track a player. Optionally link a Discord member to mention. Skips old games. |
| `/track edit player:Name#TAG [new_riot_id] [member] [region] [platform] [clear_member]` | Manage Server | Change the Riot ID, region, platform, or linked member of a tracked player. |
| `/track modes` | Manage Server | Open a multi-select menu to choose the game modes to track for this server. |
| `/track remove riot_id:Name#TAG` | Manage Server | Stop tracking a player. |
| `/track channel channel:#channel` | Manage Server | Set the channel for match result posts. |
| `/track list` | Everyone | Show tracked players for this server. Private reply. |
| `/track matches [player] [count]` | Everyone | Show recent stats for a tracked player. Defaults to your linked player. |
| `/track leaderboard [days]` | Everyone | Show Competitive stats for tracked players, ranked by average Performance Score, then ACS. Top three are medal-marked. |
| `/track comments thresholds [high_threshold] [low_threshold]` | Manage Server | View or change the comment score thresholds for this server. |
| `/track comments add player comment tier` | Manage Server | Add a custom high or low comment for a player. |
| `/track comments remove player [tier] [comment]` | Manage Server | Remove custom comments for a player. |
| `/track status` | Everyone | Show the channel, poll interval, last poll, and data source. Private reply. |

`region` choices: `na`, `eu`, `ap`, `kr`, `br`, `latam`. `platform` choices:
`pc`, `console`. If you omit them, the bot uses `DEFAULT_REGION` and
`DEFAULT_PLATFORM`.

## Setup

### 1. Create the Discord bot

1. Open <https://discord.com/developers/applications> and create a new
   application.
2. Open the **Bot** page, reset the token, and copy it.
3. Open **OAuth2 > URL Generator**. Select scopes `bot` and
   `applications.commands`, and permissions **Send Messages** and
   **Embed Links**.
4. Open the generated URL and add the bot to your server.
5. You do not need any privileged intents.

### 2. Get a HenrikDev API key

Create a free API key at <https://api.henrikdev.xyz/dashboard/>. If the
dashboard asks for Discord verification, join the HenrikDev Discord
(<https://discord.com/invite/X3GaVkX2YN>), verify, and use the `#get-a-key`
channel to select **VALORANT (Basic Key)**.

### 3. Install and configure

On Windows PowerShell:

```powershell
cd valorant-tracker-bot
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

On macOS or Linux:

```bash
cd valorant-tracker-bot
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env in your editor.
```

Put your Discord token and HenrikDev API key in `.env`:

```dotenv
DISCORD_TOKEN=your-discord-bot-token
HENRIK_API_KEY=your-henrikdev-api-key
```

### 4. Run the bot

```powershell
python bot.py
```

Keep the process running while you want the bot online. The bot syncs its slash
commands when it starts. Discord can take a short time to show new global
commands after the first start.

### 5. Set up the server in Discord

```text
/track channel channel:#valorant-games
/track add riot_id:YourName#YOURTAG member:@YourName
/track add riot_id:SecondName#YOURTAG region:na
```

When you add a player, the bot checks the Riot ID and marks the latest games as
already seen. New games after that point are posted in the announcement channel.

## Free hosting on Render with Neon

A Render free web service has no persistent disk. Local files are lost on
every restart or redeploy. Use a free Neon Postgres database for the data
instead.

1. Install the Neon CLI and sign in: `npm i -g neon@latest`, then
   `neon login`.
2. In the `valorant-tracker-bot` folder, link your Neon project:
   `neon init -y --org-id <org-id> --project-id <project-id>`. This writes
   `DATABASE_URL` to `.env`.
3. Copy your local data to Neon: `python scripts/migrate_to_neon.py`. The
   script keeps existing rows, so it is safe to run again.
4. Push the code to a Git repository and create a **Web Service** on Render
   with the free instance type. Use these settings:
   - Build command: `pip install -r requirements.txt`
   - Start command: `python bot.py`
5. In the Render dashboard, add `DISCORD_TOKEN`, `HENRIK_API_KEY`, and
   `DATABASE_URL` under **Environment**. Get the value of `DATABASE_URL` from
   the Neon console or from the **Connect** button of your Neon project. Do
   not commit `.env` to Git.

The bot starts a small health page on the `PORT` that Render sets (default
`8080`). `GET /` and `GET /health` return `{"status": "ok", "bot": "..."}`.

Important: a Render free web service sleeps after 15 minutes without incoming
HTTP or WebSocket traffic. A Discord bot only makes outgoing connections, so
it goes offline while it sleeps. Use a free pinger to call the health page
every 10 minutes:

1. Deploy the bot and open `https://<your-service>.onrender.com/health` in a
   browser. It must show `{"status": "ok", ...}`. The first load takes about
   a minute while Render wakes the service.
2. Create a free account at <https://cron-job.org>.
3. Create a cron job with the URL
   `https://<your-service>.onrender.com/health`, method `GET`, and schedule
   **every 10 minutes**. Save it.
4. Check the job history after a few runs. Each run must show HTTP status
   `200`.

UptimeRobot (<https://uptimerobot.com>) also works. Add an HTTP(s) monitor
with the same URL and a 10-minute interval. The free plan gives 750 instance
hours per month, which is enough for one bot that runs all month.

Edit `comments.txt` in Git, not in the Render dashboard. The dashboard edit is
lost on the next restart.

## Configuration

| Variable | Required | Default | Notes |
| --- | --- | --- | --- |
| `DISCORD_TOKEN` | Yes | — | Bot token from the Discord Developer Portal. |
| `HENRIK_API_KEY` | Yes | — | HenrikDev API key. |
| `DEFAULT_REGION` | No | `eu` | Used by `/track add` when `region` is omitted. |
| `DEFAULT_PLATFORM` | No | `pc` | `pc` or `console`. |
| `POLL_INTERVAL_SECONDS` | No | `300` | How often the bot checks match history. Minimum `60`. |
| `HISTORY_LIMIT` | No | `10` | Recent games fetched when `/track add` skips old games. Range `1`–`10`. |
| `POLL_HISTORY_LIMIT` | No | `2` | Recent games checked per player on each poll. Range `1`–`10`. Keep at `1`–`2` for the free API key. |
| `DATABASE_PATH` | No | `data/valorant_tracker.db` | SQLite file for players, settings, and stats. Ignored when `DATABASE_URL` is set. |
| `DATABASE_URL` | No | — | Postgres connection string (Neon). When set, the bot stores all data in Postgres. |
| `COMMENTS_FILE` | No | `comments.txt` | Text file with funny comments for extreme Performance Scores. |
| `HOST` | No | `0.0.0.0` | Address the health page listens on. Keep `0.0.0.0` on Render. |
| `PORT` | No | `8080` | Port for the health page. Render sets `PORT` itself. |
| `LOG_LEVEL` | No | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL`. |

The free HenrikDev key has a limit of 30 requests per minute and a 300-second
cache. A poll uses one request plus background game lookups for each player,
and the cost is higher when `POLL_HISTORY_LIMIT` is larger. Keep
`POLL_HISTORY_LIMIT` at `1`–`2` when you track many players. A shorter poll
interval does not get fresher data on the free key and uses more requests.

## Game mode filter

Use `/track modes` to open a menu with all known game modes: Competitive,
Unrated, Swiftplay, Premier, Deathmatch, Team Deathmatch, Spike Rush,
Escalation, Replication, Snowball Fight, Skirmish, Knockout, and Custom Game.
The selected modes show as checked. Keep all modes selected to track every
mode. The filter applies to the whole server. Games in other modes are marked
as seen but are not posted and are not saved to the leaderboard. The default
is all modes.

## Performance Score

Each game card shows a **Performance Score** from 0 to 500. The bot uses the
Riot Performance Score from the HenrikDev match data when it is available.
This is the same 0–500 score used in the game and on tracker.gg. If the API
has no score for a game, the bot estimates one from damage, kills, deaths,
assists, and headshots compared with the other players in the same match.
`/track matches` and `/track leaderboard` also show the score. The leaderboard
is ranked by average Performance Score, then ACS.

## Funny comments

The bot reads `comments.txt` on each result post. You can change the file while
the bot runs. A player with a score **above** the high threshold gets a line
from `[high]`. A player with a score **below** the low threshold gets a line
from `[low]`. Change the limits in the `[settings]` section or per server with
`/track comments thresholds`. Custom player comments can be added and removed
in Discord with `/track comments add` and `/track comments remove`.

For personal comments in the file, add a section for one Discord user or one
Riot ID:

```ini
[member:123456789012345678:high]
They have done it again. Somebody stop them.

[player:Alice#EU1:low]
Alice, we still love you. Please queue again.
```

Use the Discord user ID for `[member:...]` sections. The bot checks a member
section first, then a player section, then the general list. If a player has no
comment for that score range, the bot adds no comment. Set `COMMENTS_FILE` in
`.env` to use a different file. If the file is missing, the bot uses its
built-in comments.

## How it works

1. `/track add` fetches the player's latest games from HenrikDev, saves their
   stats, and marks them as seen.
2. The background poll checks the latest `POLL_HISTORY_LIMIT` games for each
   tracked player. One fetch is reused when the same player is tracked in more
   than one server. Games in game modes that are not selected are marked as
   seen and skipped.
3. Games already marked as seen are ignored. A shared game is collected only
   once, even if several tracked players return it. If a new game already
   includes other tracked players, the bot skips their own history check for
   that poll and posts one card with all of their stats. The skipped players are
   checked again on the next poll. If the API rate limit is reached, the bot
   waits and retries that player instead of skipping them.
4. For each new completed game, the bot builds one embed. If the server has no
   announcement channel, the game is marked as seen without posting.
5. After a successful post, the game is marked as seen in SQLite. If the post
   fails, the bot retries on the next poll.
6. Stats are stored in SQLite so `/track leaderboard` works without extra API
   calls. Removing a player hides them from the leaderboard, but keeps old
   rows in the database.
7. When a tracked player changes Riot ID with `/track edit`, saved stats move
   to the new Riot ID. Region and platform changes apply from the next poll.

Match data comes from `<https://api.henrikdev.xyz>`. Player and match links use
these tracker.gg pages:

- `https://tracker.gg/valorant/profile/riot/{Name}%23{TAG}/overview`
- `https://tracker.gg/valorant/match/{match_id}`

## Tests

Tests use a local fake API server and fake match data. They do not connect to
Discord or HenrikDev.

```powershell
pip install -r requirements-dev.txt
pytest
```

You can also check that the bot imports and its config check runs:

```powershell
python -c "import bot"
python bot.py
```

`python bot.py` stops with a clear configuration error when `.env` is missing
required values.

## Limits

- The HenrikDev API is unofficial and can change or go down without notice. It
  is not intended for large public production bots.
- The bot only sees games that the API can read. Hidden match history or privacy
  settings can hide games.
- The bot detects new games on the next poll. It does not detect a game while it
  is still in progress.
- After a long time offline, the bot only catches games within
  `POLL_HISTORY_LIMIT` of each player's latest history.
