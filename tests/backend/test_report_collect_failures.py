"""리포트 수집의 실패 경로(네이버·카카오): 목록을 못 받으면 빈 결과, 최신 회차 조회 하나가 실패해도 나머지는 담고, 성인 작품을 확인하지 못하면 실행 로그에 남긴다."""
import asyncio
from types import SimpleNamespace as NS

from app import db
from app.sites.naver import daily_plus, naver_api
from app.core import job_status
from app.sites.kakao import kakao_api
from app.config import get_settings
db.get_connection()
from app.scheduler import report_sections as rs

S = NS(request_timeout_seconds=5, artist_scan_concurrency=2, delay_seconds=0, cookie_file_path=get_settings().cookie_file_path)
LOG = []
job_status.log_line = lambda job, message: LOG.append((job, message))


async def boom(*a, **k): raise RuntimeError("down")
async def no_hidden(timeout, session): return set()
daily_plus.current_ids = no_hidden


async def main():
    # ── 1. 목록 조회 실패 → 빈 결과 ──
    naver_api.fetch_full_webtoon_list = boom; kakao_api.fetch_weekday_catalog = boom
    for collect in (rs.collect_unregistered_new_episodes, rs.collect_kakao_new_episodes, rs.collect_naver_new_titles, rs.collect_kakao_new_titles):
        assert await collect(None, S) == [], collect.__name__
    print("1) 목록 조회 실패 OK")

    # ── 2. 최신 회차 조회 하나가 실패해도 나머지는 담고 순서를 지킨다 ──
    async def naver_list(session, timeout):
        return [NS(title_id=t, title_name=f"작품{t}", has_update=True, is_new=False, is_adult=t == "2") for t in ("1", "2", "3")]
    async def naver_latest(session, title_id, timeout, cookies=None):
        if title_id == "2": raise RuntimeError("403")
        return int(title_id) * 10
    async def catalog(session, timeout, use_cache=True):
        return [{"title_id": t, "title_name": f"카{t}", "has_update": True, "is_new": False, "is_adult": t == 2, "author_names": []} for t in (1, 2, 3)]
    async def kakao_latest(session, title_id, timeout, cookies=None):
        if title_id == 2: return None
        if title_id == 3: raise RuntimeError("403")
        return f"url{title_id}"
    naver_api.fetch_full_webtoon_list, naver_api.fetch_latest_episode_no = naver_list, naver_latest
    kakao_api.fetch_weekday_catalog, kakao_api.fetch_latest_episode_url = catalog, kakao_latest
    assert await rs.collect_unregistered_new_episodes(None, S, job="discovery") == [("1", "작품1", 10), ("3", "작품3", 30)]
    assert await rs.collect_kakao_new_episodes(None, S, job="discovery") == [(1, "카1", "url1")]
    assert [job for job, _ in LOG] == ["discovery", "discovery"], LOG
    assert LOG[0][1].startswith("네이버 성인 작품 1개는") and "작품2" in LOG[0][1] and "COOKIE_DIR_HOST_PATH" in LOG[0][1]
    assert LOG[1][1].startswith("카카오 성인 작품 1개는") and "카2" in LOG[1][1] and "카카오웹툰 관리" in LOG[1][1]
    print("2) 개별 조회 실패 OK")


asyncio.run(main())
