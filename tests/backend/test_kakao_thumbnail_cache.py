"""카카오 목록 썸네일 캐시(#58) — 같은 작품 요청이 줄 서 있는 동안 잠금을 지우지 않고(새 요청이 따로 받지 않게), 캐시 파일은 다 쓴 뒤에만 최종 이름으로 둔다."""
import asyncio
import pathlib
import threading
import time

import httpx

from app import db
from app.download.kakao import kakao_cover
from app.api import kakao_webtoons
from app.config import get_settings
db.get_connection()
import app.main as m

active = {"now": 0, "max": 0, "calls": 0}
guard = threading.Lock()


def slow_missing_cover(series_id, *, filename=None, timeout=15):
    """표지를 못 받는(404) 느린 조회 — 같은 작품을 동시에 몇 개가 받는지 센다."""
    with guard:
        active["now"] += 1; active["calls"] += 1; active["max"] = max(active["max"], active["now"])
    time.sleep(0.2)
    with guard:
        active["now"] -= 1
    return None


async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        # Scenario 1: Given 같은 작품 요청 셋이 줄 서 있다 When 첫 요청이 끝난 뒤 넷째 요청이 오면
        #             Then 넷째도 같은 잠금에 줄 서서, 같은 작품을 동시에 두 번 받지 않는다. 다 끝나면 잠금은 지워진다
        kakao_cover.fetch_official_cover_bytes = slow_missing_cover
        first = [asyncio.create_task(c.get("/api/kakao-thumbnail/888")) for _ in range(3)]
        await asyncio.sleep(0.3)                                                  # 첫 요청은 끝났고 둘째가 받는 중
        late = asyncio.create_task(c.get("/api/kakao-thumbnail/888"))
        results = await asyncio.gather(*first, late)
        assert all(r.status_code == 404 for r in results)
        assert active["max"] == 1 and active["calls"] == 4, active
        assert kakao_webtoons._kakao_thumbnail_locks == {}
        print("1) 줄 선 요청이 있는 동안 잠금 유지 OK")

        # Scenario 2: When 캐시 파일을 쓰다가 도중에 실패하면 Then 잘린 파일이 캐시로 남지 않고(임시 파일도 없음), 다음 요청이 다시 받는다
        kakao_cover.fetch_official_cover_bytes = lambda series_id, *, filename=None, timeout=15: b"\xff\xd8" + b"x" * 1000
        real_write = pathlib.Path.write_bytes
        def half_write(self, data):
            real_write(self, data[: len(data) // 2])
            raise OSError("디스크 가득 참")
        pathlib.Path.write_bytes = half_write
        try:
            try:
                await c.get("/api/kakao-thumbnail/999")
            except OSError:
                pass
        finally:
            pathlib.Path.write_bytes = real_write
        cache_dir = kakao_cover.thumbnail_cache_dir(get_settings().database_path)
        assert not (cache_dir / "999.jpg").exists() and not list(cache_dir.glob("999*")), list(cache_dir.iterdir())
        r = await c.get("/api/kakao-thumbnail/999")
        assert r.status_code == 200 and len(r.content) == 1002 and (cache_dir / "999.jpg").stat().st_size == 1002
        print("2) 잘린 캐시 파일 없음 OK")

asyncio.run(main())
print("ALL OK")
