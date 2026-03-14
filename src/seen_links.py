from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

STORE_DEFAULT = Path("data/seen_links.json")


def load_seen_links(store_path: Path = STORE_DEFAULT) -> dict[str, str]:
    """Load {url: iso_timestamp} from store_path. Returns {} if absent or corrupt."""
    if not store_path.exists():
        logger.info("Seen-links store not found at %s — starting fresh", store_path)
        return {}
    try:
        data = json.loads(store_path.read_text(encoding="utf-8"))
        logger.info("Loaded %d seen links from %s", len(data), store_path)
        return data
    except json.JSONDecodeError as e:
        logger.warning("Corrupt seen-links store at %s (%s) — starting fresh", store_path, e)
        return {}


def filter_new_links(links: set[str], seen: dict[str, str]) -> list[str]:
    """Return sorted list of links not already in seen. Logs harvest/skip/new counts."""
    new = sorted(url for url in links if url not in seen)
    skipped = len(links) - len(new)
    logger.info(
        "Link filter: %d harvested, %d already seen, %d new",
        len(links), skipped, len(new),
    )
    return new


def mark_links_seen(urls: list[str], seen: dict[str, str], seen_at: str) -> None:
    """Add url -> seen_at into seen in-place. Does not write to disk."""
    for url in urls:
        seen[url] = seen_at


def save_seen_links(seen: dict[str, str], store_path: Path = STORE_DEFAULT) -> None:
    """Atomically write seen dict to store_path (sorted keys, pretty-printed JSON).
    Non-fatal: logs error on failure, leaves existing store intact."""
    try:
        store_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = store_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(dict(sorted(seen.items())), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.rename(store_path)
        logger.info("Saved %d seen links to %s", len(seen), store_path)
    except Exception as e:
        logger.error("Failed to save seen-links store: %s", e)
