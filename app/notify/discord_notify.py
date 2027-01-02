"""
신작 자동추가 웹훅 알림.

완결 확인(구독해제/알람제외) 관련 로직은 discord_bot.py의 실시간 Gateway 봇으로
이전되었다 — 예전에는 REST 폴링 + 텍스트 명령 스레드였지만, 이제 discord.py
Gateway 연결로 완결 감지 즉시 버튼 메시지를 보내고 클릭을 바로 처리한다.
"""

import asyncio
import logging

import aiohttp

from app.notify import discord_config
from app.constants import DISCORD_MESSAGE_CHUNK_LIMIT

log = logging.getLogger(__name__)

RATE_LIMIT_RETRIES = 3  # 429(속도 제한)를 받은 조각을 다시 보내는 횟수
_MAX_RETRY_WAIT_SECONDS = 30.0  # 디스코드가 아주 긴 시간을 알려 줘도 이만큼만 기다린다


def _split_message(text: str, limit: int = DISCORD_MESSAGE_CHUNK_LIMIT) -> list[str]:
    """한도(limit) 안에서 줄 단위로 나눈다. 디스코드는 한 메시지가 한도를 넘거나 비어 있으면 통째로 거부하므로, 빈 조각은 만들지 않고
    한 줄 자체가 한도보다 길면 그 줄을 한도 길이로 잘라서 나눈다."""
    if len(text) <= limit:
        return [text]
    chunks, current = [], ""
    for line in text.split("\n"):
        for piece in [line[i : i + limit] for i in range(0, len(line), limit)] or [""]:
            if current and len(current) + len(piece) + 1 > limit:
                chunks.append(current)
                current = piece
            else:
                current = f"{current}\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks


async def send_webhook_notification(session: aiohttp.ClientSession, message: str) -> bool:
    """웹훅으로 보낸다. 모두 보냈으면 True, 웹훅이 없거나 보낼 내용이 없거나 하나라도 실패하면 False(알림 기록을 남길지 정하는 데 쓴다)."""
    webhook_url = discord_config.get_webhook_url()
    if not webhook_url or not message.strip():
        return False
    all_sent = True
    for chunk in _split_message(message):
        if not await _post_chunk(session, webhook_url, chunk):
            all_sent = False
    return all_sent


async def _post_chunk(session: aiohttp.ClientSession, webhook_url: str, chunk: str) -> bool:
    """조각 하나를 보낸다. 속도 제한(429)이면 Retry-After만큼 기다렸다가 그 조각만 다시 보낸다(이미 나간 조각이 중복되지 않게)."""
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        try:
            async with session.post(webhook_url, json={"content": chunk}) as resp:
                if resp.status == 204:
                    return True
                if resp.status != 429 or attempt == RATE_LIMIT_RETRIES:
                    log.error("웹훅 전송 실패: %s %s", resp.status, await resp.text())
                    return False
                wait = _retry_after_seconds(resp)
        except Exception as e:
            log.error("웹훅 전송 예외: %s", e)
            return False
        await asyncio.sleep(wait)
    return False


def _retry_after_seconds(resp) -> float:
    try:
        return min(float(resp.headers.get("Retry-After", 1)), _MAX_RETRY_WAIT_SECONDS)
    except (AttributeError, TypeError, ValueError):
        return 1.0


async def send_test_webhook_message() -> tuple[bool, str]:
    """설정 페이지의 '웹훅 테스트' 버튼에서 호출."""
    webhook_url = discord_config.get_webhook_url()
    if not webhook_url:
        return False, "웹훅 URL이 설정되지 않았습니다."
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                webhook_url, json={"content": "✅ 웹훅 테스트 메시지입니다. 정상적으로 연결되어 있습니다."}
            ) as resp:
                if resp.status == 204:
                    return True, "테스트 메시지를 전송했습니다."
                return False, f"전송 실패: HTTP {resp.status} — {await resp.text()}"
    except Exception as e:
        return False, f"전송 실패: {e}"
