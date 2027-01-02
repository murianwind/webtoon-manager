"""백그라운드로 도는 수동 작업은 이미 실행 중이면 409로 거절하고, 예외가 나도 '실행 중'에 고정되지 않는다(#54 네이버 수동 다운로드, #66 메타 동기화·작가/태그 동기화)."""
import asyncio

import httpx

from app import db
from app.core import job_status
from app.sites.naver import naver_api
from app.subscription import tracker
db.get_connection()
import app.main as m

gate = asyncio.Event()


async def wait_gate(*a, **k):
    await gate.wait()
    return 0


async def settle(job):
    for _ in range(100):
        await asyncio.sleep(0.02)
        if job_status.snapshot()[job]["status"] != "running":
            return


async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        # Scenario 1: 네이버 수동 다운로드 — Given 하나가 받는 중 When 또 누르면 Then 409(카카오 수동 다운로드와 같은 칸이라 서로 막는다)
        real_info = naver_api.fetch_title_info
        async def slow_info(session, title_id, timeout):
            await gate.wait(); return None
        naver_api.fetch_title_info = slow_info
        r1 = await c.post("/api/manual-download/run", json={"title_id": "1", "episode_nos": [1]})
        r2 = await c.post("/api/manual-download/run", json={"title_id": "1", "episode_nos": [2]})
        assert r1.status_code == 200 and r2.status_code == 409 and "진행 중" in r2.json()["detail"], (r1.text, r2.text)
        r3 = await c.post("/api/kakao-manual/run", json={"series_id": 1, "numbers": [1]})
        assert r3.status_code in (400, 409)                                         # 쿠키가 없으면 400, 있으면 409 — 어느 쪽이든 시작하지 않는다
        gate.set(); await settle("manual"); gate.clear()
        assert job_status.snapshot()["manual"]["status"] == "error"                  # 정보 조회 실패로 끝남
        print("1) 수동 다운로드 중복 실행 막음 OK")

        # Scenario 2: Given 받는 중 예상하지 못한 예외 When 끝나면 Then '실행 중'에 남지 않고 오류로 끝나며, 다시 시작할 수 있다
        async def broken_info(session, title_id, timeout):
            raise RuntimeError("예상 못한 오류")
        naver_api.fetch_title_info = broken_info
        assert (await c.post("/api/manual-download/run", json={"title_id": "1", "episode_nos": [1]})).status_code == 200
        await settle("manual")
        snap = job_status.snapshot()["manual"]
        assert snap["status"] == "error" and any("예상 못한 오류" in line for line in snap["log"]), snap
        naver_api.fetch_title_info = real_info
        print("2) 예외에도 실행 중 고정 없음 OK")

        # Scenario 3: 메타 동기화 — Given 도는 중 When 또 누르면 Then 409, 끝나면 다시 시작할 수 있다
        tracker.sync_metadata_for_all = wait_gate
        assert (await c.post("/api/metadata/sync")).status_code == 200
        r = await c.post("/api/metadata/sync"); assert r.status_code == 409 and "메타 동기화" in r.json()["detail"], r.text
        gate.set(); await settle("metadata_sync"); gate.clear()
        assert job_status.snapshot()["metadata_sync"]["status"] == "success"
        print("3) 메타 동기화 중복 실행 막음 OK")

        # Scenario 4: 작가/태그 동기화 — 같은 규칙
        tracker.resync_registry = wait_gate
        assert (await c.post("/api/registry/resync")).status_code == 200
        r = await c.post("/api/registry/resync"); assert r.status_code == 409 and "작가/태그 동기화" in r.json()["detail"], r.text
        gate.set(); await settle("registry"); gate.clear()
        assert job_status.snapshot()["registry"]["status"] == "success"
        assert (await c.post("/api/registry/resync")).status_code == 200                # 끝나면 다시 시작할 수 있다
        gate.set(); await settle("registry")
        print("4) 작가/태그 동기화 중복 실행 막음 OK")

asyncio.run(main())
print("ALL OK")
