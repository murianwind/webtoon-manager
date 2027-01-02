"""관심 작가 API(네이버·카카오)의 선택/해제/삭제 응답을 고정한다."""
import asyncio
from urllib.parse import quote

import httpx

from app import db, repository
from app.sites.kakao import kakao_api
db.get_connection()
import app.main as m


async def main():
    async def found(session, name, timeout): return [] if name == "없는작가" else [{"title_id": 1}]
    kakao_api.search_by_author = found
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://t") as c:
        out = lambda aid, name, enabled: {"author_id": aid, "author_name": name, "enabled": enabled, "is_origin": False}
        r = await c.post("/api/watched-authors", json={"author_id": " 11 ", "author_name": "가"}); assert r.json() == out("11", "가", True), r.text
        r = await c.post("/api/watched-authors/11/disable"); assert r.json() == out("11", "가", False), r.text
        r = await c.post("/api/watched-authors/11/enable", json={"author_name": "가"}); assert r.json() == out("11", "가", True), r.text
        r = await c.post("/api/watched-authors/12/disable", json={"author_name": "나"}); assert r.json() == out("12", "나", False), r.text
        print("1) 네이버 선택/해제 OK")

        r = await c.post("/api/kakao/watched-authors", json={"author_name": " 카 작가 "}); assert r.json() == out("카 작가", "카 작가", True), r.text
        r = await c.post(f"/api/kakao/watched-authors/{quote('카 작가')}/disable"); assert r.json() == out("카 작가", "카 작가", False), r.text
        r = await c.post(f"/api/kakao/watched-authors/{quote('카 작가')}/enable"); assert r.json() == out("카 작가", "카 작가", True), r.text
        r = await c.post("/api/kakao/watched-authors", json={"author_name": "없는작가"}); assert r.status_code == 404
        assert [a.author_id for a in repository.list_watched_authors("kakao")] == ["카 작가"]
        assert sorted(a.author_id for a in repository.list_watched_authors()) == ["11", "12"]                  # 플랫폼이 섞이지 않는다
        print("2) 카카오 선택/해제 OK")

        assert (await c.delete("/api/watched-authors/11")).json() == {"status": "deleted"}
        assert (await c.delete(f"/api/kakao/watched-authors/{quote('카 작가')}")).json() == {"status": "deleted"}
        assert [a.author_id for a in repository.list_watched_authors()] == ["12"] and repository.list_watched_authors("kakao") == []
        print("3) 삭제 OK")


asyncio.run(main())
