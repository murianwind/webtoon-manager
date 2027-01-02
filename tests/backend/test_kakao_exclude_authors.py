"""목록제외한 카카오 작품의 작가도 네이버처럼 작가/태그 관리의 "사용 가능"에 올린다 — 선택됨으로는 켜지 않고, 구독 이력도 남기지 않는다."""
import asyncio

import httpx

from app import db, repository, kakao_page_download as kpd
db.get_connection()
import app.main as m

ABOUT = {}
async def fake_about(self, series_id):
    return ABOUT.get(series_id)
kpd.KakaoPageClient.fetch_about = fake_about


def about(*roles):
    return {"author_list": [{"name": n, "role": r} for n, r in roles]}


def authors():
    return {a.author_id: a.enabled for a in repository.list_watched_authors("kakao")}


async def until(condition):
    for _ in range(200):
        if condition():
            return True
        await asyncio.sleep(0.02)
    return False


async def main():
    body = {"title": "제외작품", "thumbnail_url": "u", "author_summary": "글쓴이, 원작가"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        # ── 1. 목록제외하면 원작자가 '사용 가능'(꺼짐)에 오른다 (자동 등록 설정이 켜져 있어도 선택됨이 아니다) ──
        ABOUT[1] = about(("글쓴이", "writer"), ("원작가", "original_author"))
        assert (await c.post("/api/kakao-webtoons/1/exclude", json=body)).status_code == 200
        assert await until(lambda: "원작가" in authors()), authors()
        assert authors() == {"원작가": False}, authors()
        assert not [e for e in repository.list_job_history(50) if e["job_name"] == "subscription"]
        print("1) 목록제외 → 원작자 사용 가능 OK")

        # ── 2. 이미 선택된 작가는 끄지 않는다 ──
        repository.upsert_watched_author("선택작가", "선택작가", True, "kakao")
        ABOUT[2] = about(("선택작가", "writer"), ("새글", "writer"))
        await c.post("/api/kakao-webtoons/2/exclude", json=body)
        assert await until(lambda: "새글" in authors()), authors()
        assert authors()["선택작가"] is True and authors()["새글"] is False
        print("2) 선택된 작가 유지 OK")

        # ── 3. 작품 정보를 못 받아도 제외는 된다 ──
        before = authors()
        assert (await c.post("/api/kakao-webtoons/3/exclude", json=body)).status_code == 200
        await asyncio.sleep(0.2)
        assert repository.get_kakao_webtoon(3)["status"] == repository.STATUS_EXCLUDED and authors() == before
        print("3) 정보 조회 실패 시에도 제외 OK")


asyncio.run(main())
