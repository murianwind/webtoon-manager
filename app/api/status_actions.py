"""구독해제·목록으로·완전 삭제 — 네이버와 카카오가 같은 규칙을 쓴다. 플랫폼마다 다른 저장 함수와 문구만 StatusPlatform에 담는다."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import HTTPException

from app import repository


@dataclass(frozen=True)
class StatusPlatform:
    get_or_404: Callable[[str | int], Awaitable]  # 없으면 404, 있으면 저장된 작품
    status_of: Callable[[object], str]
    ever_subscribed_of: Callable[[object], bool]
    set_status: Callable[[str | int, str], None]
    hard_delete: Callable[[str | int], None]
    never_subscribed_message: str


async def unsubscribe(platform: StatusPlatform, title_id: str | int) -> None:
    await platform.get_or_404(title_id)
    await asyncio.to_thread(platform.set_status, title_id, repository.STATUS_UNSUBSCRIBED)


async def unregister(platform: StatusPlatform, title_id: str | int) -> None:
    """"목록으로" — 구독 이력이 있는 작품 전용. 완전 삭제 대신 전용 상태로 옮겨 DB 기록(과 구독 이력)을 남긴다. 구독 이력이 없으면
    이 상태를 쓸 이유가 없어서(완전 삭제로 충분) 400으로 막는다."""
    title = await platform.get_or_404(title_id)
    if not platform.ever_subscribed_of(title):
        raise HTTPException(status_code=400, detail=platform.never_subscribed_message)
    await asyncio.to_thread(platform.set_status, title_id, repository.STATUS_UNREGISTERED)


async def delete_permanently(platform: StatusPlatform, title_id: str | int) -> dict:
    """DB 기록을 완전히 지운다. 지금 받고 있는 작품을 지우는 사고를 막으려고 구독 중인 것만 막는다."""
    title = await platform.get_or_404(title_id)
    if platform.status_of(title) == repository.STATUS_ACTIVE:
        raise HTTPException(status_code=400, detail="구독 중인 웹툰은 완전 삭제할 수 없습니다.")
    await asyncio.to_thread(platform.hard_delete, title_id)
    return {"status": "deleted"}
