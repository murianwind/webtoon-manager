"""수동 다운로드 통합 검색 — 숫자를 입력했을 때 그 번호의 작품을 네이버(titleId)와 카카오페이지(작품 번호)에서 함께 찾는다.
제목/작가 검색은 플랫폼별 기존 API(/manual-download/search, /kakao-manual/search)를 화면이 동시에 부른다."""

import asyncio
import logging

import aiohttp
from fastapi import APIRouter, HTTPException

from app import repository
from app.sites.naver import daily_plus, naver_api
from app.sites.kakao import kakao_api
from app.config import get_settings

log = logging.getLogger(__name__)

router = APIRouter()


def _naver_status_label(info) -> str:
    return "완결" if info.is_finished else "휴재" if info.is_paused else "연재"


async def _naver_card(session: aiohttp.ClientSession, title_id: str, timeout: int) -> dict | None:
    if title_id in await daily_plus.current_ids(timeout, session):  # 매일+ 작품은 제목 검색처럼 번호로도 나오지 않는다
        return None
    info = await naver_api.fetch_title_info(session, title_id, timeout)
    if info is None:
        return None
    tracked = await asyncio.to_thread(repository.get, title_id)
    return {
        "platform": "naver", "title_id": title_id, "title": info.title_name, "thumbnail_url": info.thumbnail_url,
        "authors": ", ".join(dict.fromkeys([*info.writer_names, *info.painter_names])), "status": _naver_status_label(info),
        "subscription": tracked.status if tracked else None,
    }


async def _kakao_card(session: aiohttp.ClientSession, series_id: int, timeout: int) -> dict | None:
    item = await kakao_api.fetch_series_card(session, series_id, timeout)
    if item is None:
        return None
    tracked = await asyncio.to_thread(repository.get_kakao_webtoon, series_id)
    return {
        "platform": "kakao", "title_id": item["title_id"], "title": item["title_name"], "thumbnail_url": item["thumbnail_url"],
        "authors": ", ".join(item["author_names"]), "status": kakao_api.series_status_label(item),
        "subscription": tracked["status"] if tracked else None,
    }


@router.get("/manual-search/by-id")
async def manual_search_by_id(id: str):
    """그 번호의 작품 카드를 네이버 → 카카오 순으로 돌려준다. 없는 쪽은 빠지고, 한쪽 조회가 터져도 다른 쪽 결과는 돌려준다."""
    number = id.strip()
    if not number.isdigit():
        raise HTTPException(status_code=400, detail="작품 번호는 숫자만 입력할 수 있습니다.")
    settings = get_settings()
    timeout = settings.request_timeout_seconds
    kakao_on = await asyncio.to_thread(repository.get_setting, "kakao_webtoons_enabled") == "1"
    async with aiohttp.ClientSession() as session:
        lookups = [_naver_card(session, number, timeout)]
        if kakao_on:
            lookups.append(_kakao_card(session, int(number), timeout))
        outcomes = await asyncio.gather(*lookups, return_exceptions=True)
    cards = []
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            log.warning("번호로 작품을 찾는 중 오류: %s", outcome)
        elif outcome is not None:
            cards.append(outcome)
    return cards
