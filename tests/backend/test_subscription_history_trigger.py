"""정기 신작 스캔이 카카오 작품을 자동 구독하면 "구독/작가 등록" 이력의 구분이 "정기"여야 한다(수동 스캔이 한 것은 "수동")."""
import asyncio
from types import SimpleNamespace as NS

from app import db, repository
from app.subscription import tracker
from app.core import job_status
from app.sites.kakao import kakao_api
from app.download.kakao import engine as kakao_page_download
from app.notify import discord_notify
from fakes import discord_fake

db.get_connection()
S = NS(request_timeout_seconds=5, delay_seconds=0)
results = {}
async def fake_search(session, author_name, timeout): return list(results.get(author_name, []))
kakao_api.search_by_author = fake_search
discord_notify.send_webhook_notification = discord_fake([], result=None)
def no_session(): raise RuntimeError("테스트에서는 카카오에 접속하지 않는다")
kakao_page_download.new_session = no_session  # 작품 정보 조회 실패로 처리된다(이력은 그대로 남는다)

def card(i, title): return {"title_id": i, "title_name": title, "thumbnail_url": "", "author_names": ["작가A"], "is_adult": False}
def latest():
    rows = repository.list_job_history(job_name="subscription")
    return next(r for r in rows if any(NEW[0] in line for line in r["log"]))
NEW = [""]

async def scan(slot, title_id, title):
    NEW[0] = title
    results["작가A"].append(card(title_id, title))
    job_status.start(slot)
    assert await tracker.scan_kakao_authors_for_new_titles(None, S, job=slot) == 1

async def main():
    repository.set_setting("kakao_webtoons_enabled", "1")
    repository.upsert_watched_author("작가A", "작가A", True, "kakao")
    results["작가A"] = [card(100, "기존작")]
    await tracker.scan_kakao_authors_for_new_titles(None, S)  # 첫 스캔은 기준선

    await scan("discovery", 101, "정기신작")
    assert latest()["trigger_type"] == "scheduled", latest()["trigger_type"]
    await scan("discovery_manual", 102, "수동신작")
    assert latest()["trigger_type"] == "manual", latest()["trigger_type"]

    # 제외됨(구독 이력 없음)에서 다시 구독하는 경로도 같다
    repository.upsert_new_kakao_webtoon(103, "제외작", status=repository.STATUS_EXCLUDED)
    await scan("discovery", 103, "제외작")
    assert latest()["trigger_type"] == "scheduled", latest()["trigger_type"]

asyncio.run(main())
print("전부 통과")
