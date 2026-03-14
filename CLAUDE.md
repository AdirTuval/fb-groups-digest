# CLAUDE.md

## Project Overview

Daily Raspberry Pi automation that scrapes Facebook rental group posts, scores them with Claude against personal preferences, and sends a Telegram digest. Targets Israeli rental listings (Tel Aviv area, Hebrew text). Runs headlessly via an existing Chromium session connected over CDP.

## Project Status

Working prototype. Core pipeline is functional: CDP scraping, LLM scoring, Telegram delivery. However, there is a significant divergence between the README (which is outdated) and the actual code — `main.py` was recently rewritten and does not use `src/scraper.py` at all. The `src/scraper.py` module (feed-text + Haiku extraction approach) exists but is unused by the current entry point.

## Architecture

Four-stage sequential pipeline, fully async, single-process:

1. **Stage 1 — Link harvest** (`main.py`: `scroll_group()`): Playwright connects to an existing Chromium session via CDP. For each group, navigates to the group URL, scrolls 7 times (800px each, 3s delay), collects all `<a href>` links under `{group_url}/posts`. Saves all unique links to `posts_links.txt`.

2. **Stage 2 — Post extraction** (`main.py`: `extract_posts()`): Visits each post link individually, waits 3s, queries `[role="dialog"] [data-ad-rendering-role="story_message"]` for the post text. Saves raw items to `post_items.json`.

3. **Stage 3 — Scoring** (`src/scorer.py`: `score_listings()`): Sends listings to `claude-sonnet-4-6` in batches of 15. Each batch gets a 0–10 score, reasoning, matched features, extracted details (price, rooms, neighborhood, contact), and an `is_seeking` flag. Saves to `scored_listings.json`. Exponential backoff on API errors (up to 3 retries).

4. **Stage 4 — Digest + Telegram** (`src/digest.py` + `src/notifier.py`): Filters by `min_score` (default 6) and `is_seeking=False`, sorts by score descending, formats as Telegram HTML messages (max 4096 chars each), sends via `httpx` POST to Telegram Bot API.

**Important**: `src/scraper.py` implements an **alternative** two-phase approach (feed `innerText` extraction + `claude-haiku-4-5-20251001` parsing) that is NOT called by `main.py`. It is self-contained and could serve as a replacement or alternative path.

## Key Files & Their Purpose

| Path | Purpose |
|------|---------|
| `main.py` | Entry point — full pipeline: CDP link harvest → per-post text extraction → score → Telegram |
| `src/models.py` | Pydantic v2 models: `Listing`, `ScoredListing`, `DigestConfig`, `GroupConfig` |
| `src/scraper.py` | Unused alternative scraper: feed `innerText` scroll + Haiku LLM extraction (not called by `main.py`) |
| `src/scorer.py` | `score_listings()` — batched scoring via `claude-sonnet-4-6`, token cost logging, exponential backoff |
| `src/digest.py` | `compile_digest()` — filters, sorts, formats listings as Telegram HTML; splits at 4096 chars |
| `src/notifier.py` | `send_telegram_messages()` — sends messages via Telegram Bot API using `httpx` |
| `config/groups.yaml` | Facebook group URLs and names to scrape |
| `config/preferences.yaml` | Scoring preferences: price, rooms, locations, features, keywords, `min_score` |
| `.env.example` | Template for required environment variables |
| `requirements.txt` | Python dependencies |
| `.vscode/launch.json` | VS Code debug configs referencing `--start-from-stage-1/2` (flags not in current `main.py`) |

## Data Flow

```
config/groups.yaml
      |
      v
main.py: scroll_group()
  - Playwright CDP connect to CDP_URL
  - Navigate to each group URL
  - Scroll 7x (800px, 3s delay each)
  - Collect <a href> links matching {group_url}/posts/*
  - Write posts_links.txt
      |
      v
main.py: extract_posts()
  - Visit each link individually
  - Query [role="dialog"] [data-ad-rendering-role="story_message"]
  - Collect {post_url, text} dicts
  - Write post_items.json
      |
      v
src/scorer.py: score_listings()
  - Build Listing objects from dicts (fills missing fields with defaults)
  - Load preferences.yaml as raw YAML string => system prompt
  - POST to claude-sonnet-4-6 in batches of 15
  - Parse JSON response: score, reasoning, matched_features, extracted_details, is_seeking
  - Enrich Listing => ScoredListing (price_nis, rooms, location from extracted_details)
  - Write scored_listings.json
      |
      v
src/digest.py: compile_digest()
  - Filter: score >= min_score AND is_seeking == False
  - Sort by score descending
  - Format each listing as Hebrew Telegram HTML block
  - Split into messages <= 4096 chars
      |
      v
src/notifier.py: send_telegram_messages()
  - POST each message to Telegram Bot API (parse_mode=HTML)
  - Returns True if all sent successfully
```

## Environment & Setup

**Required environment variables** (copy `.env.example` to `.env`):

| Variable | Description |
|----------|-------------|
| `ANTHROPIC_API_KEY` | Anthropic API key for Claude models |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token from @BotFather |
| `TELEGRAM_CHAT_ID` | Chat ID to receive the digest |
| `CDP_URL` | Chromium DevTools Protocol URL (default: `http://localhost:9222`) |

**Install & run:**

```bash
# One-time setup
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Launch Chromium with CDP (must be logged into Facebook)
xvfb-run --auto-servernum --server-args="-screen 0 1920x1080x24" \
  chromium --remote-debugging-port=9222 --user-data-dir=/home/rpi/.config/chromium \
  --no-first-run --no-default-browser-check &

# Verify CDP is accessible
curl -s http://localhost:9222/json/version

# Run the pipeline
source venv/bin/activate
python main.py
```

**No CLI flags** exist in the current `main.py`. `CDP_URL` is read from env; `SCROLL_ITERATIONS` (7) and `SCROLL_DELAY` (3.0s) are hardcoded constants at the top of `main.py`.

**Intermediate output files** written to project root at runtime:
- `posts_links.txt` — one post URL per line from link harvest stage
- `post_items.json` — extracted `{post_url, text}` per post
- `scored_listings.json` — full scored results with reasoning

## Dependencies

| Library | Role |
|---------|------|
| `anthropic>=0.40.0` | Claude API client (`AsyncAnthropic`) for scoring (and Haiku extraction in unused `src/scraper.py`) |
| `playwright>=1.40.0` | Browser automation via CDP — scrolling, link collection, text extraction |
| `pydantic>=2.0` | Data models: `Listing`, `ScoredListing`, `DigestConfig`, `GroupConfig` |
| `pyyaml>=6.0` | Loading `groups.yaml` and `preferences.yaml` |
| `httpx>=0.27.0` | Async HTTP client for Telegram Bot API calls |
| `python-dotenv>=1.0.0` | Loading `.env` file at startup |

**External services:**
- Anthropic API (`claude-sonnet-4-6` for scoring; `claude-haiku-4-5-20251001` in unused `src/scraper.py`)
- Telegram Bot API (`https://api.telegram.org/bot{token}/sendMessage`)
- Facebook (via CDP-controlled Chromium — must be pre-authenticated)

## Key Design Decisions

- **CDP over headless browser**: Connects to an existing Chromium session the user has already logged into Facebook with, avoiding auth automation entirely.
- **Per-link extraction**: `main.py` visits each post URL individually and extracts text from a `[role="dialog"]` modal element, rather than scraping the feed as a blob. Gives cleaner per-post text but is slower (one page load + 3s wait per post).
- **Preferences as raw YAML in system prompt**: `preferences.yaml` is read as a plain text string and inserted verbatim into the scoring system prompt — simple and allows freeform descriptions without schema coupling.
- **Batched scoring (15 per call)**: Amortizes API overhead; `post_index` field allows result matching back to input when JSON order may differ.
- **Graceful degradation on scoring failure**: Failed batches produce `ScoredListing` with `score=0` and the error in `reasoning`, so listings are never silently dropped.
- **Link deduplication via `set[str]`**: During scroll_group(), links are collected into a Python set, preventing duplicate post visits.

## Advantages

- Simple linear pipeline — easy to debug by inspecting intermediate JSON files at each stage.
- Intermediate files (`posts_links.txt`, `post_items.json`) allow replaying or resuming stages manually.
- Token cost logging in scorer (`~$X.XXXX` per batch) gives clear cost visibility.
- Hebrew-aware digest UI (badges, feature icons for ללא תיווך, חניה, מרפסת, ממ"ד, etc.).
- Scoring failure is non-fatal — all listings are preserved with score=0 on API error.

## Disadvantages / Known Issues

- **README is outdated**: Describes flags (`--dry-run`, `--lookback-hours`, `--groups`, `--min-score`), a `partial_run.py`, and a `setup.sh` that do not exist in the current codebase.
- **`src/scraper.py` is dead code**: The Haiku-based feed extraction module is not called by `main.py`. The two approaches are not integrated.
- **VSCode launch configs reference nonexistent flags**: `--start-from-stage-1` and `--start-from-stage-2` in `.vscode/launch.json` are not implemented in `main.py`.
- **No lookback filtering**: The current entry point collects all visible post links regardless of age. Lookback filtering existed only in the unused `src/scraper.py` Haiku prompt.
- **No `--dry-run` mode**: The pipeline always sends to Telegram if credentials are present.
- **Hardcoded scroll constants**: `SCROLL_ITERATIONS = 7` and `SCROLL_DELAY = 3.0` in `main.py` are not configurable without editing the file.
- **Single page object for all groups**: One Playwright page is reused across all group navigation and post visits — no isolation between groups.
- **`[role="dialog"]` selector dependency**: Post text extraction assumes Facebook renders content inside a dialog modal. This is fragile to Facebook DOM changes.
- **No tests**: No test files or test framework configured anywhere in the project.
- **No logging setup in `main.py`**: Uses `print()` throughout; only `src/` modules use the `logging` module.

## Testing

No tests exist. No test directory, no test files, no test framework configured.

Manual verification: inspect intermediate output files (`posts_links.txt`, `post_items.json`, `scored_listings.json`) after each stage.

## Future Direction

Based on the gap between README/VSCode configs and current code, the intended direction likely includes:
- Re-adding CLI flags: `--dry-run`, `--lookback-hours`, `--groups`, `--min-score`
- A `--start-from-stage-N` flag to resume from a saved intermediate file (referenced in `.vscode/launch.json` but not implemented)
- Integrating or replacing `main.py` with the `src/scraper.py` feed-text approach (faster — no per-post page loads; cheaper — Haiku vs Sonnet for extraction)
- A `partial_run.py` debug script (mentioned in README, not present)
- Proper `logging` setup in `main.py` (currently uses `print()`)
