from __future__ import annotations

import logging
from datetime import date

from .models import ScoredListing, DigestParams

logger = logging.getLogger(__name__)

MAX_MESSAGE_LEN = 4096


def _score_badge(score: int) -> str:
    if score >= 9:
        return "🔥"
    elif score >= 7:
        return "⭐"
    elif score >= 5:
        return "👍"
    else:
        return "🔹"


def _feature_icons(listing: ScoredListing) -> str:
    icons = []
    features_text = " ".join(listing.matched_features).lower()
    full_text = listing.text.lower()

    if "ללא תיווך" in features_text or "ללא תיווך" in full_text:
        icons.append("✅ ללא תיווך")
    if any(kw in features_text or kw in full_text for kw in ["חיות", "כלב", "חתול", "pets"]):
        icons.append("🐾 חיות")
    if "חניה" in features_text or "חניה" in full_text:
        icons.append("🅿️ חניה")
    if "מרפסת" in features_text or "מרפסת" in full_text:
        icons.append("🌿 מרפסת")
    if "מעלית" in features_text or "מעלית" in full_text:
        icons.append("🛗 מעלית")
    if 'ממ"ד' in features_text or 'ממ"ד' in full_text:
        icons.append("🛡️ ממ\"ד")

    return " | ".join(icons) if icons else ""


def _summary_line(listing: ScoredListing) -> str:
    parts = []

    rooms = listing.rooms or listing.extracted_details.get("rooms")
    if rooms is not None:
        parts.append(f"{rooms} חד׳")

    price = listing.price_nis or listing.extracted_details.get("price_nis")
    if price:
        parts.append(f"{price:,} ₪/חודש")

    location = listing.location or listing.extracted_details.get("neighborhood")
    if location:
        parts.append(location)

    available_from = listing.extracted_details.get("available_from")
    if available_from:
        parts.append(f"מ-{available_from}")

    return " | ".join(parts) if parts else ""


def _format_listing(listing: ScoredListing, params: DigestParams) -> str:
    lines = []

    # Header: score + feature icons
    badge = _score_badge(listing.score)
    icons = _feature_icons(listing)
    header = f"{badge} <b>ציון {listing.score}/10</b>"
    if icons:
        header += f"  {icons}"
    lines.append(header)

    # Summary line
    summary = _summary_line(listing)
    if summary:
        lines.append(f"📍 {summary}")

    # Group and author
    lines.append(f"👤 {listing.author} · {listing.group_name}")

    # Timestamp
    if listing.timestamp:
        lines.append(f"🕐 {listing.timestamp}")

    # Post text preview
    text = listing.text.strip()
    if len(text) > params.post_text_preview_chars:
        text = text[:params.post_text_preview_chars].rstrip() + "…"
    lines.append(f"\n{text}")

    # Link
    if listing.post_url and "facebook.com" in listing.post_url:
        lines.append(f'\n<a href="{listing.post_url}">לפוסט המקורי ↗</a>')

    # Reasoning (brief)
    if listing.reasoning:
        reasoning = listing.reasoning
        if len(reasoning) > params.reasoning_preview_chars:
            reasoning = reasoning[:params.reasoning_preview_chars] + "…"
        lines.append(f"\n💬 <i>{reasoning}</i>")

    return "\n".join(lines)


def compile_digest(
    scored_listings: list[ScoredListing],
    min_score: int,
    total_scraped: int,
    params: DigestParams | None = None,
) -> list[str]:
    if params is None:
        params = DigestParams()
    # Filter
    passing = [
        s for s in scored_listings
        if s.score >= min_score and not s.is_seeking
    ]

    # Sort by score descending
    passing.sort(key=lambda s: s.score, reverse=True)

    today = date.today().strftime("%d/%m/%Y")
    header = (
        f"🏠 <b>דיירסט דירות — {today}</b>\n"
        f"נסרקו {total_scraped} פוסטים, עברו סינון: {len(passing)}"
    )

    if not passing:
        return [header + "\n\n😔 אין דירות רלוונטיות היום 🏠"]

    messages: list[str] = []
    current_message = header + "\n" + ("─" * 30)

    for listing in passing:
        block = "\n\n" + _format_listing(listing, params)

        if len(current_message) + len(block) > MAX_MESSAGE_LEN:
            messages.append(current_message)
            current_message = block.lstrip("\n")
        else:
            current_message += block

    if current_message:
        messages.append(current_message)

    logger.info(f"Digest compiled: {len(passing)} listings across {len(messages)} messages")
    return messages
