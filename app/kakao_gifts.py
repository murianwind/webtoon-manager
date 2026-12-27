"""카카오페이지 선물함 자동 받기 — 구독중인 작품의 선물만 받고, 받은 것을 모아 디스코드로 알린다. 설정에서 끌 수 있다(기본 켜짐)."""
import asyncio
from dataclasses import dataclass

from app import discord_notify, job_status, repository
from app.kakao_page_download import KakaoPageClient
from app.kakao_page_download.models import TodayGift

SETTING_ENABLED = "kakao_gift_claim_enabled"
_DELAY_SECONDS = 1  # 받기 요청 사이 간격


@dataclass(frozen=True)
class ClaimResult:
    claimed: list[TodayGift]
    problems: list[str]  # 받으려 했지만 받지 못한 선물("제목: 사유")


def is_enabled() -> bool:
    return repository.get_setting(SETTING_ENABLED) != "0"


def set_enabled(enabled: bool) -> None:
    repository.set_setting(SETTING_ENABLED, "1" if enabled else "0")


def _message(claimed: list[TodayGift]) -> str:
    return "\n".join([f"🎁 카카오 선물 {len(claimed)}건을 받았습니다:"] + [f"• {gift.title} · {gift.count}장" for gift in claimed])


async def claim_for_subscribed(client: KakaoPageClient, session, series_ids: set[int]) -> ClaimResult | None:
    """series_ids(구독중 작품)의 안 받은 선물을 받는다. 선물함 목록을 못 받았으면 None."""
    gifts = await client.today_gifts()
    if gifts is None:
        job_status.log_download(f"카카오 선물함 목록을 받지 못해 선물 받기를 건너뜁니다({client.gift_list_problem})")
        return None
    claimed, problems = [], []
    wanted = [g for g in gifts if g.series_id in series_ids]
    for gift in wanted:
        ok, reason = await client.claim_gift(gift)
        if ok:
            claimed.append(gift)
            job_status.log_download(f"[{gift.title}] 선물 {gift.count}장을 받았습니다")
        else:
            job_status.log_download(f"[{gift.title}] {reason}")
            problems.append(f"{gift.title}: {reason}")
        await asyncio.sleep(_DELAY_SECONDS)
    if claimed and not await discord_notify.send_webhook_notification(session, _message(claimed)):
        job_status.log_download("선물 받기 알림을 보내지 못했습니다(웹훅 없음/전송 실패)")
    return ClaimResult(claimed, problems)
