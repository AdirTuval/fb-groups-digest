#!/usr/bin/env python3
import asyncio, json, logging, os, sys, yaml
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from playwright.async_api import async_playwright
from src.models import Listing, DigestConfig, Parameters
from src.scorer import score_listings
from src.digest import compile_digest
from src.notifier import send_telegram_messages
from src.seen_links import load_seen_links, filter_new_links, mark_links_seen, save_seen_links

load_dotenv()

CDP_URL = os.getenv("CDP_URL", "http://localhost:9222")
SEEN_LINKS_PATH = Path("data/seen_links.json")

logger = logging.getLogger('fb-groups-digest')

def load_groups():
    with open("config/groups.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data.get("groups", [])

def load_parameters() -> Parameters:
    params_path = Path("config/parameters.yaml")
    if params_path.exists():
        data = yaml.safe_load(params_path.read_text(encoding="utf-8")) or {}
        return Parameters.from_yaml(data)
    logger.warning("config/parameters.yaml not found — using defaults")
    return Parameters()

async def scroll_group(page, group_url: str, params) -> set[str]:
    prefix = f"{group_url}/posts"
    logger.info("Scrolling group: %s", group_url)
    await page.goto(group_url, wait_until="domcontentloaded")
    await page.wait_for_timeout(params.scraping.page_load_wait_ms)
    links: set[str] = set()
    for i in range(params.scraping.scroll_iterations):
        await page.evaluate(f"window.scrollBy(0, {params.scraping.scroll_pixels})")
        await asyncio.sleep(params.scraping.scroll_delay_secs)
        new_links = await page.evaluate(f"""(() => {{
            const prefix = '{prefix}';
            return Array.from(document.querySelectorAll('a[href]'))
                .map(a => a.href)
                .filter(h => h.startsWith(prefix))
                .map(h => {{ const u = new URL(h); return u.origin + u.pathname.replace(/\\/?$/, '/'); }});
        }})()""")
        links.update(new_links)
        logger.debug("Scroll %d/%d — %d links so far", i+1, params.scraping.scroll_iterations, len(links))
    logger.info("Done scrolling %s — %d unique links", group_url, len(links))
    return links

async def extract_posts(page, post_links: list[str], params) -> list[dict]:
    items: list[dict] = []
    total = len(post_links)
    for i, url in enumerate(post_links):
        logger.info("Fetching post %d/%d: %s", i+1, total, url)
        try:
            await page.goto(url, wait_until="domcontentloaded")
            await asyncio.sleep(params.scraping.post_extract_wait_secs)
            el = await page.query_selector('[role="dialog"] [data-ad-rendering-role="story_message"]')
            if el is not None:
                text = (await el.inner_text()).strip()
                logger.debug("Extracted %d chars from post", len(text))
                items.append({"post_url": url, "text": text})
            else:
                logger.warning("No story_message element found — skipping %s", url)
        except Exception as e:
            logger.warning("Error fetching post %s: %s — skipping", url, e)
    return items

async def _score_items(items: list[dict], params) -> list:
    for item in items:
        item.setdefault("group_name", "")
        item.setdefault("author", "")
        item.setdefault("timestamp", None)
        item.setdefault("reaction_count", None)
    listings = [Listing(**item) for item in items]
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        logger.error("ANTHROPIC_API_KEY not set")
        return None
    preferences_yaml = Path("config/preferences.yaml").read_text(encoding="utf-8")
    scored = await score_listings(listings, preferences_yaml, api_key, params.scoring)
    return scored

async def main() -> int:
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s %(levelname)-8s %(name)-20s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    params = load_parameters()
    logger.info("Parameters loaded: scroll_iterations=%d, batch_size=%d",
                params.scraping.scroll_iterations, params.scoring.batch_size)

    run_ts = datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    run_dir = Path("runs") / run_ts
    run_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Artifacts will be saved to %s/", run_dir)

    # Stage 1: scroll groups → collect links
    logger.info("=== Stage 1: Link harvest ===")
    logger.info("Connecting to CDP at %s", CDP_URL)
    all_links: set[str] = set()
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(CDP_URL)
        except Exception as e:
            logger.error("Cannot connect to CDP at %s: %s", CDP_URL, e)
            return 1
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await context.new_page()
        try:
            groups = load_groups()
            logger.info("Loaded %d group(s) from config", len(groups))
            for g in groups:
                links = await scroll_group(page, g["url"], params)
                logger.info("Group '%s': %d links", g["name"], len(links))
                all_links |= links
            (run_dir / "01_post_links.json").write_text(
                json.dumps(sorted(all_links), ensure_ascii=False, indent=2), encoding="utf-8"
            )
            logger.info("Total %d unique post links → %s/01_post_links.json", len(all_links), run_dir)

            # Cross-run deduplication
            seen = load_seen_links(SEEN_LINKS_PATH)
            new_links = filter_new_links(all_links, seen)

            # Stage 2: visit each link → extract text
            logger.info("=== Stage 2: Post extraction — %d new links ===", len(new_links))
            if not new_links:
                logger.info("All harvested links already seen — nothing to process")
                return 0
            items = await extract_posts(page, new_links, params)

            # Mark extracted links as seen (only those successfully extracted)
            extracted_urls = [item["post_url"] for item in items]
            mark_links_seen(extracted_urls, seen, datetime.now().isoformat())
            save_seen_links(seen, SEEN_LINKS_PATH)
        finally:
            await page.close()

    (run_dir / "02_post_items.json").write_text(
        json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("Extracted %d/%d posts → %s/02_post_items.json", len(items), len(new_links), run_dir)

    # Stage 3: score
    logger.info("=== Stage 3: Scoring ===")
    prefs_path = Path("config/preferences.yaml")
    if not prefs_path.exists():
        logger.error("config/preferences.yaml not found")
        return 1
    scored = await _score_items(items, params)
    if scored is None:
        return 1
    out = [
        {
            "post_url": s.post_url,
            "text": s.text,
            "score": s.score,
            "is_seeking": s.is_seeking,
            "reasoning": s.reasoning,
            "matched_features": s.matched_features,
            "extracted_details": s.extracted_details,
        }
        for s in scored
    ]
    (run_dir / "03_scored_listings.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    logger.info("Scored %d listings → %s/03_scored_listings.json", len(scored), run_dir)

    # Stage 4: compile digest and push to Telegram
    logger.info("=== Stage 4: Digest + Telegram ===")
    config = DigestConfig.from_yaml(yaml.safe_load(prefs_path.read_text(encoding="utf-8")))
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not bot_token or not chat_id:
        logger.error("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set")
        return 1

    messages = compile_digest(scored, config.min_score, total_scraped=len(scored), params=params.digest)
    logger.info("Digest: %d message(s), %d chars total", len(messages), sum(len(m) for m in messages))
    ok = await send_telegram_messages(messages, bot_token, chat_id, timeout=params.telegram.request_timeout_secs)
    if ok:
        logger.info("Telegram: sent")
    else:
        logger.error("Telegram: FAILED")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
