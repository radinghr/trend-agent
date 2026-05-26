# trend-digest

A weekly automation that fetches trending content from YouTube, Reddit, GDELT News, and Google Trends across the DACH region (Germany, Austria, Switzerland), uses the Anthropic Claude API to synthesize the top 15 trending topics, and posts a clean digest to a Telegram channel.

Runs entirely on GitHub Actions — no server required.

## Features

- 📊 Fetches top trending YouTube videos from DE, AT, and CH separately, then merges
- 💬 Pulls hot posts from German-speaking subreddits and major DACH-relevant communities
- 🤖 Uses Claude (Anthropic API) to cluster cross-platform content into 15 distinct trending topics
- 📨 Posts a formatted weekly digest to a Telegram channel every Monday morning
- 🔒 All credentials managed via GitHub Actions secrets
- 🐍 Modern Python tooling: `uv`, `hatchling`, `src/` layout, type-checked with `mypy --strict`

## Sample Output

```
📊 Weekly Trending Topics — DACH — 2026-05-19 to 2026-05-26

1. Bundestag-Debatte über Energiepolitik
Eine kontroverse Debatte im Bundestag über neue Energiegesetze
dominiert die Schlagzeilen. Sowohl auf YouTube als auch in
politischen Subreddits wird intensiv diskutiert.
Sources: youtube, reddit

2. Champions League Halbfinale
...
```

## Prerequisites

You'll need accounts and API credentials for four services. All are free except the Anthropic API (pay-per-use, ~$0.10–0.30/week for this workload).

### 1. YouTube Data API v3

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or use an existing one)
3. Navigate to **APIs & Services → Library**, search for "YouTube Data API v3", and enable it
4. Go to **APIs & Services → Credentials → Create credentials → API key**
5. Copy the key — this is your `YOUTUBE_API_KEY`
6. (Recommended) Restrict the key to the YouTube Data API only

The free quota is 10,000 units/day. This project uses ~3 units per region × 3 regions = ~9 units per run.

### 2. Reddit API

1. Go to [reddit.com/prefs/apps](https://www.reddit.com/prefs/apps)
2. Click **Create another app** at the bottom
3. Fill in:
   - **Name**: `trend-digest`
   - **Type**: select **script**
   - **Redirect URI**: `http://localhost:8080` (not used, but required)
4. After creating, you'll see:
   - **Client ID**: the string under the app name (e.g., `abc123XYZ`)
   - **Client secret**: shown next to "secret"
5. Set your user agent string in the format: `trend-digest:v1.0 (by /u/yourusername)`

### 3. Anthropic API

1. Sign up at [console.anthropic.com](https://console.anthropic.com/)
2. Add billing details and credits (you can start with $5)
3. Go to **API Keys → Create Key**
4. Copy the key — this is your `ANTHROPIC_API_KEY`

### 4. Telegram Bot and Channel

1. **Create the bot:**
   - Open Telegram, message [@BotFather](https://t.me/BotFather)
   - Send `/newbot` and follow the prompts
   - Save the bot token — this is your `TELEGRAM_BOT_TOKEN`

2. **Create the channel:**
   - In Telegram, create a new channel (public or private)
   - Open channel settings → **Administrators → Add Admin**
   - Add your bot and grant it permission to post messages

3. **Get the channel ID:**
   - **Public channel**: use `@yourchannelname` as the `TELEGRAM_CHANNEL_ID`
   - **Private channel**: forward any message from your channel to [@userinfobot](https://t.me/userinfobot) — it will reply with the channel ID (a negative number starting with `-100`)

## GitHub Setup

### Adding Secrets

Once you have all the credentials above, add them to your GitHub repository:

1. Go to your repo on GitHub → **Settings → Secrets and variables → Actions**
2. Click **New repository secret** for each of these:

| Secret name | Value |
|---|---|
| `YOUTUBE_API_KEY` | Your YouTube Data API v3 key |
| `REDDIT_CLIENT_ID` | Reddit app client ID |
| `REDDIT_CLIENT_SECRET` | Reddit app client secret |
| `REDDIT_USER_AGENT` | e.g. `trend-digest:v1.0 (by /u/yourusername)` |
| `ANTHROPIC_API_KEY` | Anthropic API key |
| `TELEGRAM_BOT_TOKEN` | Token from BotFather |
| `TELEGRAM_CHANNEL_ID` | `@channelname` or numeric ID |

### Enabling the Workflow

The workflow runs weekly on Monday at 09:00 UTC (11:00 Berlin time during summer, 10:00 in winter) via cron. You can also trigger it manually:

1. Go to your repo → **Actions**
2. Select the **Weekly Trend Digest** workflow
3. Click **Run workflow**

## Local Development

### Setup

```bash
# Clone and enter the repo
git clone https://github.com/yourusername/trend-digest.git
cd trend-digest

# Install uv if you don't have it
curl -LsSf https://astral.sh/uv/install.sh | sh

# Install dependencies
uv sync

# Copy the env template and fill in your credentials
cp .env.example .env
# Edit .env with your API keys
```

### Running Locally

```bash
# Send a test message to verify Telegram setup
uv run trend-digest test-telegram

# Fetch raw data without analyzing or posting (debugging)
uv run trend-digest fetch-only

# Run the full pipeline
uv run trend-digest run

# Override the region (e.g., test with just Germany)
uv run trend-digest run --region DE
```

### Testing & Linting

```bash
# Run tests
uv run pytest

# Lint
uv run ruff check

# Format
uv run ruff format

# Type check
uv run mypy src
```

## Configuration

Non-secret settings can be customized via environment variables (or in `.env` for local dev):

| Variable | Default | Description |
|---|---|---|
| `LOOKBACK_DAYS` | `7` | Days of data to fetch per run; drives GDELT timespan and Reddit time filter |
| `REGION_CODE` | `DACH` | `DACH` for all three, or single code: `DE`, `AT`, `CH` |
| `YOUTUBE_MAX_RESULTS` | `25` | Trending videos to fetch per country |
| `REDDIT_SUBREDDITS` | (see below) | Comma-separated subreddit names |
| `REDDIT_POSTS_PER_SUB` | `25` | Posts to fetch per subreddit |
| `ANTHROPIC_MODEL` | `claude-opus-4-7` | Anthropic model to use |

**Default subreddits:** `de,Austria,Switzerland,germany,wien,Finanzen,Nachrichten,europe,worldnews`

**`LOOKBACK_DAYS` mapping:** `1` → Reddit `day` filter / GDELT `1d`; `2–7` → `week` / `Nd`; `8–30` → `month`; `31–365` → `year`.

To change any of these in the scheduled run, edit the `env:` section in `.github/workflows/weekly-digest.yml`.

## How DACH Region Handling Works

YouTube's API only accepts one `regionCode` at a time, so the YouTube fetcher makes three parallel calls (DE, AT, CH) and merges the results, deduplicating by video ID. Each item's metadata records its source country.

Reddit has no native region filter, so we target DACH-relevant subreddits — both German-language communities and broader European/world news subs that surface region-relevant content.

The Claude analyzer sees all items together and clusters them into cross-platform topics, naturally weighting topics that appear across multiple sources and countries.

## Project Structure

```
trend-digest/
├── .github/workflows/      # CI and scheduled digest workflows
├── src/trend_digest/
│   ├── cli.py              # Click CLI entry point
│   ├── config.py           # Pydantic settings
│   ├── models.py           # Data models
│   ├── fetchers/           # Different sources fetchers
│   ├── analyzer.py         # Claude API integration
│   ├── telegram.py         # Telegram publisher
│   └── pipeline.py         # Main orchestrator
├── tests/                  # Pytest test suite
├── pyproject.toml
└── README.md
```

## Customizing the Digest

- **Different region**: change `REGION_CODE` to `DE`, `AT`, `CH`, or any single ISO 3166-1 alpha-2 code
- **Different subreddits**: edit `REDDIT_SUBREDDITS`
- **Different schedule**: edit the cron expression in `.github/workflows/weekly-digest.yml`. Use [crontab.guru](https://crontab.guru/) to build expressions. Note that GitHub Actions cron is in UTC.
- **Different lookback window**: set `LOOKBACK_DAYS` to any positive integer (e.g. `14` for a fortnightly digest)
- **Cheaper LLM**: set `ANTHROPIC_MODEL=claude-sonnet-4-6` to reduce API costs significantly
- **More or fewer topics**: edit the prompt in `src/trend_digest/analyzer.py` (currently asks for exactly 15)

## Troubleshooting

**The workflow runs but no message arrives:**
- Run `uv run trend-digest test-telegram` locally to verify Telegram setup
- Ensure the bot is an admin in the channel with "Post Messages" permission
- Double-check the `TELEGRAM_CHANNEL_ID` format (public: `@name`, private: `-100...`)

**YouTube returns 403 quota exceeded:**
- The daily quota resets at midnight Pacific Time
- Check your quota usage in Google Cloud Console

**Reddit returns 401:**
- Verify the app type is **script** (not web or installed)
- Confirm `REDDIT_USER_AGENT` follows the format `name:version (by /u/username)`

**Claude returns invalid JSON:**
- The analyzer retries automatically once
- If it persistently fails, try a different model or shorten the input

## License

MIT