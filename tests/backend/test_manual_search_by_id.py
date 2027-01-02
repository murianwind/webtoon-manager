"""수동 다운로드 — 숫자를 입력했을 때 그 번호의 작품을 네이버(titleId)와 카카오페이지(작품 번호)에서 찾아 카드 정보로 돌려준다.

제목 검색 결과와 같은 모양의 카드(플랫폼 표시, 제목, 표지, 구독 상태)이고, 그 번호의 작품이 없는 쪽은 조용히 빠진다(오류로 알리지 않는다).
"""
import asyncio

import httpx

from app import db, repository
from app.sites.naver import daily_plus, naver_api
from app.sites.kakao import kakao_api
from app.models import TitleInfo
db.get_connection()
import app.main as m


def naver_info(title_id, name):
    return TitleInfo(title_id=title_id, title_name=name, synopsis="", is_adult=False, webtoon_type="webtoon", is_finished=False,
                     thumbnail_url=f"https://n/{title_id}.jpg", is_paused=True, writer_names=["글작가"], painter_names=["그림작가"])


NAVER = {"123": naver_info("123", "네이버 123")}
KAKAO = {123: {"title_id": 123, "title_name": "카카오 123", "thumbnail_url": "https://k/123.jpg", "author_names": ["가", "나"], "is_finished": True, "is_paused": False}}
CALLS = {"naver": [], "kakao": []}
HIDDEN = set()


async def fake_naver(session, title_id, timeout_seconds):
    CALLS["naver"].append(title_id)
    return NAVER.get(title_id)


async def fake_kakao(session, series_id, timeout_seconds):
    CALLS["kakao"].append(series_id)
    return KAKAO.get(series_id)


async def fake_hidden(timeout_seconds, session=None):
    return set(HIDDEN)


naver_api.fetch_title_info = fake_naver
kakao_api.fetch_series_card = fake_kakao
daily_plus.current_ids = fake_hidden


async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        get = lambda q: c.get("/api/manual-search/by-id", params={"id": q})

        # Scenario 1: 카카오를 안 쓰면 네이버만 조회한다(카카오는 요청도 보내지 않는다)
        repository.set_setting("kakao_webtoons_enabled", "0")
        r = await get("123")
        assert r.status_code == 200, r.text
        assert [(x["platform"], x["title_id"], x["title"]) for x in r.json()] == [("naver", "123", "네이버 123")], r.json()
        assert CALLS["kakao"] == [], CALLS
        print("1) 카카오 꺼짐 — 네이버만 조회 OK")

        # Scenario 2: 카카오를 쓰면 양쪽에서 찾고, 카드 정보(표지/작가/상태/구독 상태)를 채운다 — 네이버가 먼저
        repository.set_setting("kakao_webtoons_enabled", "1")
        repository.upsert_new("123", "네이버 123"); repository.set_status("123", repository.STATUS_ACTIVE)
        r = await get("123")
        got = {x["platform"]: x for x in r.json()}
        assert [x["platform"] for x in r.json()] == ["naver", "kakao"], r.json()
        n, k = got["naver"], got["kakao"]
        assert n["thumbnail_url"] == "https://n/123.jpg" and n["subscription"] == "active" and n["authors"] == "글작가, 그림작가" and n["status"] == "휴재", n
        assert k["title_id"] == 123 and k["title"] == "카카오 123" and k["thumbnail_url"] == "https://k/123.jpg" and k["authors"] == "가, 나" and k["status"] == "완결" and k["subscription"] is None, k
        print("2) 양쪽 조회 + 카드 정보 OK")

        # Scenario 3: 그 번호의 작품이 한쪽에 없으면 그쪽만 빠진다(오류 아님)
        NAVER.pop("123")
        r = await get("123")
        assert r.status_code == 200 and [x["platform"] for x in r.json()] == ["kakao"], r.json()
        KAKAO.pop(123)
        r = await get("123")
        assert r.status_code == 200 and r.json() == [], r.json()
        print("3) 없는 번호는 조용히 빠짐 OK")

        # Scenario 4: 매일+ 작품은 번호로도 나오지 않는다(제목 검색과 같은 규칙)
        NAVER["852534"] = naver_info("852534", "매일플러스"); HIDDEN.add("852534")
        r = await get("852534")
        assert r.json() == [], r.json()
        print("4) 매일+ 제외 OK")

        # Scenario 5: 숫자가 아니거나 비어 있으면 400, 한쪽 조회가 예외로 터져도 다른 쪽 결과는 돌려준다
        assert (await get("abc")).status_code == 400 and (await get("  ")).status_code == 400
        NAVER["123"] = naver_info("123", "네이버 123"); KAKAO[123] = {"title_id": 123, "title_name": "카카오 123", "thumbnail_url": "", "author_names": [], "is_finished": False, "is_paused": False}
        async def boom(session, series_id, timeout_seconds): raise RuntimeError("카카오 장애")
        kakao_api.fetch_series_card = boom
        r = await get("123")
        assert r.status_code == 200 and [x["platform"] for x in r.json()] == ["naver"], r.json()
        print("5) 잘못된 입력 400 / 한쪽 예외에도 나머지 결과 OK")

asyncio.run(main())
print("ALL OK")
