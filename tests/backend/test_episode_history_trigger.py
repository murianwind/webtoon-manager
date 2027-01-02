"""다운로드 이력의 수동/정기 구분과, 이용권 사용이 거절된 회차의 실패 기록 + 거절 사유(결과 코드/메시지) 로그.

- 이력 한 줄마다 "정기(scheduled)" 또는 "수동(manual)"이 남는다(옛 기록은 빈 값 — 모름).
- 서버가 이용권 사용을 거절하면(HTTP 200인데 결과 코드가 0이 아님) 그 회차는 이력에 "실패"로 남고, 실행 이력(로그)에는 결과 코드와 메시지가 나온다.
  이용권이 없어서 건너뛴 회차(요청을 보내지 않은 것)는 실패로 기록하지 않는다.
"""
import asyncio
import json
import tempfile
import time

import aiohttp
import httpx

from app import db, repository
from app.core import job_status
from app.sites.kakao import kakao_page_auth as auth
from app.download.kakao import engine as kp
from app import scheduler
from app.download.kakao import kakao_cover
from app.config import get_settings
from fake_kakao_rental_site import JPG, SITE, FakeSession, Site, item
db.get_connection()
import app.main as m

aiohttp.ClientSession = FakeSession
_o = asyncio.sleep
async def _ns(x): await _o(0)
asyncio.sleep = _ns
kakao_cover.fetch_official_cover_bytes = lambda sid, **k: JPG
use_posts = lambda site: [p for p in site.posts if p[0].endswith("ticket/use")]


def rows(series_id="1"):  # 한 시나리오 안에서 받은 회차는 작품 번호/폴더가 같으면 "이미 받음"이라 다시 받지 않는다 — 시나리오마다 새 작품 번호와 새 폴더를 쓴다
    return sorted((r["episode_no"], r["status"], r["error_msg"], r["trigger_type"]) for r in repository.list_episode_history_since("2000-01-01") if r["title_id"] == series_id)


def clear_history():
    with db.write_transaction() as cx: cx.execute("DELETE FROM episode_history")


def repository_records_trigger():
    # Scenario 1: 이력에 수동/정기가 저장되고 조회에 나온다. 모르면(옛 기록/생략) 빈 값
    clear_history()
    repository.add_episode_history("10", "작품", 1, "1화", "success", trigger_type=repository.JOB_TRIGGER_MANUAL)
    repository.add_episode_history("10", "작품", 2, "2화", "failed", "오류", trigger_type=repository.JOB_TRIGGER_SCHEDULED)
    repository.add_episode_history("10", "작품", 3, "3화", "success")
    assert [(r["episode_no"], r["trigger_type"]) for r in repository.list_episode_history_since("2000-01-01")] == [(1, "manual"), (2, "scheduled"), (3, "")]
    page, total = repository.list_episode_history()
    assert total == 3 and {r["episode_no"]: r["trigger_type"] for r in page} == {1: "manual", 2: "scheduled", 3: ""}
    assert {r["trigger_type"] for r in repository.list_episode_history_window("2000-01-01", "2999-01-01")} == {"manual", "scheduled", ""}
    assert {r["trigger_type"] for r in repository.list_episode_history_between("2000-01-01", "2999-01-01")} == {"manual", "scheduled", ""}
    # 알 수 없는 값은 기록하지 않는다(실행 이력과 같은 규칙)
    try: repository.add_episode_history("10", "작품", 4, "4화", "success", trigger_type="auto"); raise AssertionError("예외가 나야 한다")
    except ValueError: pass
    assert len(repository.list_episode_history_since("2000-01-01")) == 3
    print("1) 이력에 수동/정기 저장 OK")


async def api_exposes_trigger():
    # Scenario 2: 이력 조회 API가 구분을 돌려준다
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        data = (await c.get("/api/episode-history")).json()
    assert {i["episode_no"]: i["trigger_type"] for i in data["items"]} == {1: "manual", 2: "scheduled", 3: ""}, data
    print("2) 이력 API OK")


async def kakao_manual():
    # Scenario 3: 카카오 수동 다운로드 — 받은 회차는 "수동 성공", 이용권 사용이 거절된 회차는 "수동 실패"(사유 짧게), 로그에는 결과 코드/메시지.
    #   5002번(2화)만 서버가 거절한다 — 수동은 하나가 거절돼도 고른 다음 회차는 계속한다
    clear_history()
    repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, tempfile.mkdtemp())
    auth.save_cookies(auth.parse_cookie_export(json.dumps([{"domain": ".kakao.com", "name": n, "value": "v", "path": "/", "expirationDate": time.time() + 25 * 86400} for n in auth.REQUIRED_COOKIES])))
    SITE["site"] = site = Site([item(1, free=True), item(2, blocked=True), item(3, blocked=True), item(4, blocked=True)], rental=5, fail_use=[5002])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        assert (await c.post("/api/kakao-manual/run", json={"series_id": 1, "numbers": [1, 2, 3], "use_rental_tickets": True})).status_code == 200
        end = time.time() + 5
        while time.time() < end:
            st = (await c.get("/api/jobs/status")).json().get("manual") or {}
            if st.get("status") and st["status"] != "running": break
            await _o(0.02)
    log_text = "\n".join(st["log"])
    assert rows() == [(1, "success", "", "manual"), (2, "failed", "이용권 사용 거절", "manual"), (3, "success", "", "manual")], rows()
    assert "2번 회차: 대여권 사용(RT01)에 실패했습니다(HTTP 200, 결과 코드 9: 사용 불가) — 건너뜀" in log_text, log_text
    print("3) 카카오 수동: 수동 구분 + 거절 회차 실패 기록 + 사유 로그 OK")

    # Scenario 4: 대여권이 없어서 건너뛴 회차(요청을 보내지 않음)는 실패로 기록하지 않는다
    clear_history()
    SITE["site"] = site = Site([item(1, free=True), item(2, blocked=True)], rental=0, ticket_type=None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        assert (await c.post("/api/kakao-manual/run", json={"series_id": 1, "numbers": [1, 2], "use_rental_tickets": True})).status_code == 200
        end = time.time() + 5
        while time.time() < end:
            st = (await c.get("/api/jobs/status")).json().get("manual") or {}
            if st.get("status") and st["status"] != "running": break
            await _o(0.02)
    assert rows() == [(1, "success", "", "manual")] and use_posts(site) == [], rows()
    print("4) 이용권이 없어 건너뛴 회차는 기록하지 않음 OK")

    # Scenario 4-2: 앞 회차가 거절됐던 흔적이 뒤 회차에 번지지 않는다 — 보유 1장: 2화 거절 → 3화는 열림(0장) → 4화는 장수가 모자라 요청도 안 보내고 건너뜀(실패로 기록하지 않음)
    clear_history()
    SITE["site"] = site = Site([item(1, free=True), item(2, blocked=True), item(3, blocked=True), item(4, blocked=True)], rental=1, fail_use=[5002])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        assert (await c.post("/api/kakao-manual/run", json={"series_id": 1, "numbers": [2, 3, 4], "use_rental_tickets": True})).status_code == 200
        end = time.time() + 5
        while time.time() < end:
            st = (await c.get("/api/jobs/status")).json().get("manual") or {}
            if st.get("status") and st["status"] != "running": break
            await _o(0.02)
    assert rows() == [(2, "failed", "이용권 사용 거절", "manual"), (3, "success", "", "manual")] and "4번 회차: 대여권이 부족합니다 — 건너뜀" in "\n".join(st["log"]), (rows(), st["log"])
    print("4-2) 거절 흔적이 뒤 회차에 번지지 않음 OK")


async def kakao_auto():
    # Scenario 5: 카카오 정기 다운로드 — 받은 회차는 "정기 성공", 거절된 회차는 "정기 실패"로 거기서 멈춘다. 리포트용 실패 목록(failures)은 늘리지 않는다(예전 그대로)
    settings = get_settings(); clear_history()
    repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, tempfile.mkdtemp())
    repository.set_setting("kakao_rental_ticket_auto_use", "1")
    repository.upsert_new_kakao_webtoon(2, "작품", status=repository.STATUS_ACTIVE)
    job_status.start("download")
    SITE["site"] = site = Site([item(1, free=True), item(2, blocked=True), item(3, blocked=True)], rental=5, fail_use=[5002], on_issue="N")
    failures = []
    await scheduler._download_kakao_subscriptions(settings, failures)
    assert rows("2") == [(1, "success", "", "scheduled"), (2, "failed", "이용권 사용 거절", "scheduled")] and failures == [], (rows("2"), failures)
    assert len(use_posts(site)) == 1
    log_text = "\n".join(job_status.snapshot()["download"]["log"])
    assert "2번 회차: 대여권 사용(RT01)에 실패했습니다(HTTP 200, 결과 코드 9: 사용 불가) — 이 작품의 대여권 사용은 여기서 멈춥니다" in log_text, log_text
    print("5) 카카오 정기: 정기 구분 + 거절 회차 실패 기록 + 사유 로그 OK")

    # Scenario 6: 정기 스케줄이 아니라 "수동 실행"(실행 화면)으로 돈 경우는 같은 이력이 "수동"으로 남는다
    clear_history(); repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, tempfile.mkdtemp())
    repository.upsert_new_kakao_webtoon(3, "작품", status=repository.STATUS_ACTIVE)
    SITE["site"] = Site([item(1, free=True), item(2, blocked=True)], rental=5, fail_use=[5002], on_issue="N")
    await scheduler._download_kakao_subscriptions(settings, [], trigger_type=repository.JOB_TRIGGER_MANUAL, only=[repository.get_kakao_webtoon(3)])
    assert rows("3") == [(1, "success", "", "manual"), (2, "failed", "이용권 사용 거절", "manual")], rows("3")
    print("6) 수동 실행으로 돈 카카오 다운로드는 수동으로 기록 OK")


async def waitfree_refused():
    # Scenario 7: 기다무 사용을 서버가 거절해도 같은 방식으로 남는다 — 정기(자동 다운로드)는 "정기 실패", 수동은 "수동 실패", 로그에는 결과 코드/메시지
    settings = get_settings(); clear_history()
    repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, tempfile.mkdtemp())
    repository.set_setting("kakao_rental_ticket_auto_use", "0")
    repository.upsert_new_kakao_webtoon(4, "작품", status=repository.STATUS_ACTIVE)
    job_status.start("download")
    SITE["site"] = Site([item(1, free=True), item(2)], rental=0, waitfree=True, fail_use=[5002], on_issue="N")
    failures = []
    await scheduler._download_kakao_subscriptions(settings, failures, only=[repository.get_kakao_webtoon(4)])
    assert rows("4") == [(1, "success", "", "scheduled"), (2, "failed", "이용권 사용 거절", "scheduled")] and failures == [], (rows("4"), failures)
    assert "2번 회차: 기다무 사용에 실패했습니다(HTTP 200, 결과 코드 9: 사용 불가) — 여기서 멈춥니다" in "\n".join(job_status.snapshot()["download"]["log"])
    print("7) 기다무 거절 — 정기 실패 기록 + 사유 로그 OK")

    # Scenario 8: 수동 다운로드에서 기다무 사용이 거절돼도 "수동 실패"로 남는다
    clear_history(); repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, tempfile.mkdtemp())
    SITE["site"] = Site([item(1, free=True), item(2)], rental=0, waitfree=True, fail_use=[5002])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        assert (await c.post("/api/kakao-manual/run", json={"series_id": 5, "numbers": [2]})).status_code == 200
        end = time.time() + 5
        while time.time() < end:
            st = (await c.get("/api/jobs/status")).json().get("manual") or {}
            if st.get("status") and st["status"] != "running": break
            await _o(0.02)
    assert rows("5") == [(2, "failed", "이용권 사용 거절", "manual")], rows("5")
    print("8) 기다무 거절 — 수동 실패 기록 OK")


async def repeated_refusal():
    # Scenario 9: 서버가 같은 회차를 계속 거절해도 정기 실행은 직전과 같은 실패 줄을 또 만들지 않는다(수동은 누를 때마다 남긴다)
    settings = get_settings(); clear_history()
    repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, tempfile.mkdtemp())
    repository.set_setting("kakao_rental_ticket_auto_use", "1")
    repository.upsert_new_kakao_webtoon(6, "작품", status=repository.STATUS_ACTIVE)
    only = lambda: [repository.get_kakao_webtoon(6)]
    SITE["site"] = Site([item(1, free=True), item(2, blocked=True)], rental=5, fail_use=[5002], on_issue="N")
    await scheduler._download_kakao_subscriptions(settings, [], only=only())
    await scheduler._download_kakao_subscriptions(settings, [], only=only())
    assert rows("6") == [(1, "success", "", "scheduled"), (2, "failed", "이용권 사용 거절", "scheduled")], rows("6")
    await scheduler._download_kakao_subscriptions(settings, [], only=only(), trigger_type=repository.JOB_TRIGGER_MANUAL)      # 수동 실행은 시도한 기록을 남긴다
    assert rows("6")[1:] == [(2, "failed", "이용권 사용 거절", "manual"), (2, "failed", "이용권 사용 거절", "scheduled")], rows("6")
    await scheduler._download_kakao_subscriptions(settings, [], only=only())                                                    # 직전(수동)도 같은 거절이라 정기는 또 남기지 않는다
    assert len(rows("6")) == 3, rows("6")
    # 거절이 풀려서 받은 뒤에 다시 거절되면 새로 남긴다(직전 기록이 거절이 아니므로)
    SITE["site"] = Site([item(1, free=True), item(2, blocked=True), item(3, blocked=True)], rental=5, fail_use=[5003], on_issue="N")
    await scheduler._download_kakao_subscriptions(settings, [], only=only())
    assert (2, "success", "", "scheduled") in rows("6") and (3, "failed", "이용권 사용 거절", "scheduled") in rows("6"), rows("6")
    print("9) 정기 실행의 반복 거절은 한 줄만 OK")


def report_includes_refusal():
    # Scenario 10: 거절로 남긴 실패 줄은 디스코드 리포트의 "실패한 작품" 목록에도 나간다(리포트가 다운로드 이력의 실패 줄을 읽는다 — 의도한 동작으로 고정)
    from app.scheduler.report_message import build_report_message
    clear_history()
    repository.add_episode_history("7", "거절작", 2, "2화", "failed", kp.TICKET_REFUSED_NOTE, platform="kakao", trigger_type="scheduled")
    failed = [r for r in repository.list_episode_history_since("2000-01-01") if r["status"] == "failed"]
    message = build_report_message([], failed, {})
    assert "❌ 실패한 작품 (1):" in message and "거절작" in message, message
    print("10) 거절 줄은 리포트 실패 목록에도 나간다 OK")


repository_records_trigger()
asyncio.run(api_exposes_trigger())
asyncio.run(kakao_manual())
asyncio.run(kakao_auto())
asyncio.run(waitfree_refused())
asyncio.run(repeated_refusal())
report_includes_refusal()
print("ALL OK")
