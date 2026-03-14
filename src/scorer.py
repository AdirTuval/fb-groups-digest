from __future__ import annotations

import asyncio
import json
import logging

import anthropic

from .models import Listing, ScoredListing, ScoringParams

logger = logging.getLogger(__name__)


def _build_system_prompt(preferences_yaml: str) -> str:
    return f"""You are a real estate assistant helping to score apartment rental listings in Israel (primarily Tel Aviv).

The user's preferences are:
{preferences_yaml}

Your job is to analyze each listing and score it from 0-10 based on how well it matches the preferences above.

Scoring guidelines:
- 9-10: Excellent match — meets price, size, location, and has desired features
- 7-8: Good match — meets most criteria with minor shortcomings
- 5-6: Acceptable — meets some criteria but has notable issues
- 3-4: Poor match — misses key criteria
- 0-2: Bad match — clearly outside preferences or disqualifying factors

For each listing also:
- Extract structured details: price_nis (integer), rooms (float), neighborhood (string), available_from (string), contact (string)
- List matched features (e.g. "ללא תיווך", "חיות מחמד", "מרפסת")
- Determine if this is a SEEKING post (someone looking for an apartment, not offering one)
- Write brief reasoning in Hebrew or English

IMPORTANT: Return ONLY valid JSON — no markdown, no explanation outside the JSON.
"""


def _build_user_message(listings: list[Listing], start_index: int) -> str:
    items = []
    for i, listing in enumerate(listings):
        items.append({
            "post_index": start_index + i,
            "group": listing.group_name,
            "author": listing.author,
            "timestamp": listing.timestamp,
            "text": listing.text,
        })

    return f"""Score these {len(listings)} apartment listings. Return a JSON array of objects, one per listing.

Each object must have:
- post_index (integer, matching the input)
- score (integer 0-10)
- reasoning (string)
- matched_features (array of strings)
- extracted_details (object with: price_nis, rooms, neighborhood, available_from, contact — use null for unknown)
- is_seeking (boolean — true if this person is LOOKING for an apartment, not offering one)

Listings:
{json.dumps(items, ensure_ascii=False, indent=2)}
"""


async def _score_batch_with_retry(
    client: anthropic.AsyncAnthropic,
    listings: list[Listing],
    start_index: int,
    preferences_yaml: str,
    params: ScoringParams,
) -> list[dict]:
    system_prompt = _build_system_prompt(preferences_yaml)
    user_message = _build_user_message(listings, start_index)

    for attempt in range(params.max_retries):
        try:
            response = await client.messages.create(
                model=params.model,
                max_tokens=params.max_tokens,
                system=system_prompt,
                messages=[{"role": "user", "content": user_message}],
            )

            # Log token usage
            usage = response.usage
            input_cost = (usage.input_tokens / 1_000_000) * params.input_cost_per_million_tokens
            output_cost = (usage.output_tokens / 1_000_000) * params.output_cost_per_million_tokens
            logger.info(
                f"Scoring batch (start={start_index}): "
                f"{usage.input_tokens} in + {usage.output_tokens} out tokens, "
                f"~${input_cost + output_cost:.4f}"
            )

            content = response.content[0].text.strip()
            # Strip markdown code fences if present
            if content.startswith("```"):
                content = content.split("```")[1]
                if content.startswith("json"):
                    content = content[4:]
            results = json.loads(content)
            return results

        except (json.JSONDecodeError, IndexError) as e:
            logger.error(f"Failed to parse scoring response (attempt {attempt + 1}): {e}")
            if attempt == params.max_retries - 1:
                raise
        except anthropic.APIError as e:
            wait = 2 ** attempt
            logger.warning(f"API error (attempt {attempt + 1}): {e}. Retrying in {wait}s...")
            if attempt == params.max_retries - 1:
                raise
            await asyncio.sleep(wait)

    return []


async def score_listings(
    listings: list[Listing],
    preferences_yaml: str,
    anthropic_api_key: str,
    params: ScoringParams | None = None,
) -> list[ScoredListing]:
    if not listings:
        return []

    if params is None:
        params = ScoringParams()

    client = anthropic.AsyncAnthropic(api_key=anthropic_api_key)
    scored: list[ScoredListing] = []

    # Process in batches
    for batch_start in range(0, len(listings), params.batch_size):
        batch = listings[batch_start: batch_start + params.batch_size]
        logger.info(f"Scoring batch {batch_start // params.batch_size + 1}: {len(batch)} listings")

        try:
            results = await _score_batch_with_retry(
                client, batch, batch_start, preferences_yaml, params
            )

            # Map results back to listings
            result_by_index = {r["post_index"]: r for r in results}
            for i, listing in enumerate(batch):
                idx = batch_start + i
                result = result_by_index.get(idx, {})

                details = result.get("extracted_details", {}) or {}
                listing_data = listing.model_dump()
                listing_data["price_nis"] = details.get("price_nis") or listing.price_nis
                listing_data["rooms"] = details.get("rooms") or listing.rooms
                listing_data["location"] = details.get("neighborhood") or listing.location
                listing_data["contact_info"] = details.get("contact") or listing.contact_info
                scored.append(
                    ScoredListing(
                        **listing_data,
                        score=int(result.get("score", 0)),
                        reasoning=result.get("reasoning", ""),
                        matched_features=result.get("matched_features", []),
                        extracted_details=details,
                        is_seeking=bool(result.get("is_seeking", False)),
                    )
                )

        except Exception as e:
            logger.error(f"Failed to score batch starting at {batch_start}: {e}")
            # Add unscored versions so we don't lose listings
            for listing in batch:
                scored.append(
                    ScoredListing(
                        **listing.model_dump(),
                        score=0,
                        reasoning=f"Scoring failed: {e}",
                        matched_features=[],
                        extracted_details={},
                        is_seeking=False,
                    )
                )

    logger.info(f"Scored {len(scored)} listings total")
    return scored
