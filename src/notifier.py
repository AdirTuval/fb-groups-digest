from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"


async def send_telegram_messages(
    messages: list[str],
    bot_token: str,
    chat_id: str,
    timeout: float = 30.0,
) -> bool:
    url = TELEGRAM_API.format(token=bot_token)
    all_ok = True

    async with httpx.AsyncClient(timeout=timeout) as client:
        for i, message in enumerate(messages, 1):
            payload = {
                "chat_id": chat_id,
                "text": message,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
            try:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
                if data.get("ok"):
                    logger.info(f"Telegram message {i}/{len(messages)} sent successfully")
                else:
                    logger.error(f"Telegram API error on message {i}: {data}")
                    all_ok = False
            except httpx.HTTPStatusError as e:
                logger.error(f"HTTP error sending message {i}: {e.response.status_code} {e.response.text}")
                all_ok = False
            except httpx.RequestError as e:
                logger.error(f"Request error sending message {i}: {e}")
                all_ok = False

    return all_ok
