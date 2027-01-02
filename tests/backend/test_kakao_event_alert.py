"""카카오페이지 웹툰 이벤트 알림 — 이벤트 목록을 웹툰 전체목록/구독 작품과 대조해서 새로 맞은 이벤트를 디스코드로 알린다(app/notify/kakao_events.py)."""
import asyncio
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app import db, repository
from app.notify import discord_config, discord_notify, kakao_events, report_dispatch
from app.sites.kakao import kakao_api
from app.catalog import kakao_catalog
from app.scheduler import report_job, report_tick
from fakes import AsyncResponse, discord_fake

db.get_connection()
KST = ZoneInfo("Asia/Seoul")
def at(d, h, mi=0): return datetime(2026, 11, d, h, mi, tzinfo=KST).astimezone(timezone.utc)
run = asyncio.run
kakao_api._REQUEST_INTERVAL_SECONDS = 0

def card(title, caption, scheme): return {"title": title, "caption": caption, "scheme": scheme}
def series_card(title, caption, n): return card(title, caption, f"kakaopage://open/landing/series/list?reference=page%2Flanding%2F{n}")
def web_card(title, caption, uid): return card(title, caption, f"kakaopage://open/webview/event?hash_uid={uid}")


class Site:
    """이벤트 목록(2쪽)과 기획전 작품 목록을 돌려주는 가짜 카카오페이지."""

    def __init__(self):
        self.pages = [[series_card("구독작 기획전", "완결 기념!", 1), series_card("미구독작", "3다무!", 2)],
                      [web_card("해제작", "캐시 선물", "abc"), web_card("연말 결산 이벤트", "최대 1만 캐시", "zzz"),
                       series_card("제외작", "무료", 3), series_card("목록에 없는 작품", "무료", 4), card("리캡", "", "kakaopage://open/webview/recap?year=2026")]]
        self.series = {"page/landing/1": [101, 999], "page/landing/2": [102], "page/landing/3": [104], "page/landing/4": [555]}
        self.calls, self.list_status, self.broken = [], 200, set()

    def get(self, url, params=None, **kwargs):
        params = dict(params or {})
        self.calls.append((url, params))
        if url == kakao_api.KAKAO_EVENT_LIST_URL:
            page = int(params["page"])
            return AsyncResponse(self.list_status, {"result": {"list": self.pages[page], "is_end": page == len(self.pages) - 1}})
        reference = params["reference"]
        if reference in self.broken:
            return AsyncResponse(404, {})
        return AsyncResponse(200, {"result": {"list": [{"series_id": i} for i in self.series[reference]], "is_end": True}})

    def series_calls(self): return [p["reference"] for u, p in self.calls if u == kakao_api.KAKAO_SERIES_LIST_URL]

    async def __aenter__(self): return self
    async def __aexit__(self, *exc): return False


def catalog(*pairs):
    items = [{"title_id": i, "title_name": t} for i, t in pairs]
    kakao_catalog.snapshot = lambda: (items, 1.0)

def collect(site, **kwargs):
    events, _ = run(kakao_events.collect(site, 10, **kwargs))
    return events

def reset(quiet=()):
    for key in (kakao_events.SETTING_STATE, kakao_events.SETTING_ENABLED, kakao_events.SCHEDULE.done_key, kakao_events.SCHEDULE.retry_key):
        repository.set_setting(key, None)
    repository.set_setting("kakao_webtoons_enabled", "1")
    report_dispatch.set_quiet_hours(list(quiet))
    discord_config.set_webhook_url("https://discord.test/hook")

# 목록: 101 구독중, 102 미구독, 103 구독해제(완결이라 전체목록에 없음), 104 제외됨
repository.upsert_new_kakao_webtoon(101, "구독작", status=repository.STATUS_ACTIVE)
repository.upsert_new_kakao_webtoon(103, "해제작", status=repository.STATUS_UNSUBSCRIBED)
repository.upsert_new_kakao_webtoon(104, "제외작", status=repository.STATUS_EXCLUDED)
catalog((101, "구독작"), (102, "미구독작"), (104, "제외작"))

# Scenario: 전체목록·구독·구독해제 작품의 이벤트만 상태와 링크를 붙여 돌려준다(제외됨/목록 밖/리캡/묶음 행사는 뺀다)
reset(); site = Site()
found = collect(site)
assert [(e.status, e.title, e.caption) for e in found] == [("구독중", "구독작", "완결 기념!"), ("미구독", "미구독작", "3다무!"), ("구독해제", "해제작", "캐시 선물")], found
assert [e.url for e in found] == ["https://page.kakao.com/landing/series/list/page/landing/1/", "https://page.kakao.com/landing/series/list/page/landing/2/", "https://page.kakao.com/event/abc"]
assert found[0].event_title == "구독작 기획전"
print("1) 대조 OK")

# Scenario: 알렸다고 기록한 이벤트는 다시 나오지 않고, 문구가 바뀌면 새 이벤트다. 기획전 작품 목록은 한 번만 받는다
kakao_events.remember(found)
site = Site()
assert collect(site) == []
assert site.series_calls() == [], site.series_calls()
site.pages[0][1] = series_card("미구독작", "시즌2 컴백!", 2)
assert [e.caption for e in collect(site)] == ["시즌2 컴백!"]
assert [e.caption for e in collect(Site(), include_seen=True)] == ["완결 기념!", "3다무!", "캐시 선물"]
print("2) 한 번만 OK")

# Scenario: 작품 목록을 못 받은 기획전은 건너뛰고 다음에 다시 받는다 / 이벤트 목록이나 전체목록이 없으면 실패다
reset(); site = Site(); site.broken = {"page/landing/2"}
assert [e.title for e in collect(site)] == ["구독작", "해제작"]
site.broken = set(); site.calls = []
assert "미구독작" in [e.title for e in collect(site)] and site.series_calls() == ["page/landing/2"]
site = Site(); site.list_status = 404
try: collect(site); raise AssertionError("목록 실패를 알려야 한다")
except RuntimeError: pass
catalog()
try: collect(Site()); raise AssertionError("전체목록이 비어 있으면 대조할 수 없다")
except RuntimeError: pass
catalog((101, "구독작"), (102, "미구독작"), (104, "제외작"))
print("3) 실패 처리 OK")

# Scenario: 기존 알림 시각에 하루 한 번 — 끄거나 카카오 관리가 꺼져 있으면 나가지 않는다
reset()
assert kakao_events.is_enabled() and not kakao_events.SCHEDULE.standalone_due(at(2, 6, 59)) and kakao_events.SCHEDULE.standalone_due(at(2, 7))
repository.set_setting(kakao_events.SETTING_ENABLED, "0"); assert not kakao_events.SCHEDULE.standalone_due(at(2, 7)) and not kakao_events.SCHEDULE.should_attach(at(2, 7))
repository.set_setting(kakao_events.SETTING_ENABLED, None); repository.set_setting("kakao_webtoons_enabled", "0"); assert not kakao_events.SCHEDULE.standalone_due(at(2, 7))
print("4) 발송 시점 OK")

# Scenario: 1분 확인이 시각이 되면 모두 보내고, 다음 날에 새 이벤트가 없으면 "없다"고 한 번 알린다(사용자 요청)
sent = []; discord_notify.send_webhook_notification = discord_fake(sent)
reset(); site = Site(); report_job.aiohttp.ClientSession = lambda *a, **k: site
run(report_tick._event_step(at(2, 7)))
assert len(sent) == 1 and "카카오 웹툰 이벤트 (3)" in sent[0], sent
assert "• [구독중] 구독작 · 구독작 기획전 · 완결 기념! [바로가기](<https://page.kakao.com/landing/series/list/page/landing/1/>)" in sent[0], sent[0]
assert "• [미구독] 미구독작 · 3다무! [바로가기]" in sent[0], "이벤트 제목이 작품명과 같으면 한 번만"
run(report_tick._event_step(at(2, 8))); run(report_tick._event_step(at(3, 7)))
assert len(sent) == 2 and "새 이벤트가 없습니다" in sent[-1] and kakao_events.SCHEDULE.is_done(at(3, 8)), sent
print("5) 단독 발송 OK")

# Scenario: 전송이 실패하면 기록하지 않고 10분 뒤 다시 보낸다
reset(); sent.clear(); discord_notify.send_webhook_notification = discord_fake(sent, result=False)
run(report_tick._event_step(at(2, 7)))
assert not kakao_events.SCHEDULE.is_done(at(2, 7)) and not kakao_events.SCHEDULE.standalone_due(at(2, 7, 5))
discord_notify.send_webhook_notification = discord_fake(sent)
sent.clear(); run(report_tick._event_step(at(2, 7, 10)))
assert len(sent) == 1 and "(3)" in sent[0]
print("6) 재시도 OK")

# Scenario: 이벤트가 40개를 넘어도 생략하지 않는다
many = [kakao_events.Event(f"k{i}", "미구독", f"작품{i}", f"작품{i}", "c", "u") for i in range(60)]
from app.scheduler.report_message import build_event_message
assert "작품59" in build_event_message(many) and build_event_message([]) == ""
print("7) 전부 나열 OK")

# Scenario: 발송하지 않는 시간이 있으면 끝난 뒤 첫 다운로드 리포트에 얹고, 조회가 실패해도 리포트는 나간다
def download_row():
    report_job._select_report_rows = lambda test, until: ([{"status": "success", "platform": "kakao", "title_name": "구독작", "title_id": 101, "episode_no": 1}], False)
download_row(); report_job.stalled_episodes.should_attach = lambda now: False; report_job.list_alert.should_attach = lambda now: False
report_job.report_seen.remember_rows = lambda rows: None
async def no_new(*a, **k): return [], []
report_job.collect_new_title_section = no_new
report_job.collect_new_episode_sections = no_new
reset([{"start_hour": 23, "start_minute": 0, "end_hour": 6, "end_minute": 0, "days": []}]); sent.clear(); report_job.aiohttp.ClientSession = lambda *a, **k: Site()
run(report_job.send_batch_report("2026-11-02T00:00:00+00:00", now=at(2, 9)))
assert len(sent) == 1 and "받은 작품" in sent[0] and "카카오 웹툰 이벤트 (3)" in sent[0] and kakao_events.SCHEDULE.is_done(at(2, 9)), sent
reset(); sent.clear(); broken = Site(); broken.list_status = 404; report_job.aiohttp.ClientSession = lambda *a, **k: broken
run(report_job.send_batch_report("2026-11-02T00:00:00+00:00", now=at(2, 9)))
assert len(sent) == 2 and "이벤트 알림 실패" in sent[0] and "받은 작품" in sent[1] and "이벤트" not in sent[1] and not kakao_events.SCHEDULE.is_done(at(2, 9)), sent  # 조회 실패는 따로 알린다
print("8) 리포트에 얹기 OK")

# Scenario: 테스트 발송은 이미 알린 이벤트도 보여 주고 기록을 건드리지 않는다 — 단, 카카오 관리가 꺼져 있으면 테스트 발송에도 넣지 않는다
reset(); kakao_events.remember(collect(Site())); sent.clear(); report_job.aiohttp.ClientSession = lambda *a, **k: Site()
run(report_job._run_report(test=True, now=at(2, 9)))
assert "카카오 웹툰 이벤트 (3)" in sent[-1] and not kakao_events.SCHEDULE.is_done(at(2, 9))
repository.set_setting("kakao_webtoons_enabled", "0"); sent.clear()
run(report_job._run_report(test=True, now=at(2, 9)))
assert "이벤트" not in sent[-1], sent
print("8-2) 테스트 발송 OK")

# Scenario: 설정 API — 기본 켜짐, 끄고 켤 수 있다
from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app)
reset()
assert client.get("/api/settings/kakao-event-alert").json() == {"enabled": True}
assert client.post("/api/settings/kakao-event-alert", json={"enabled": False}).json() == {"enabled": False} and not kakao_events.is_enabled()
print("9) 설정 API OK")

# Scenario: 캐시한 작품 모음은 그날만 쓴다 — 다음 날에는 추가된 작품을 알리고, 빈 목록은 캐시하지 않는다
reset(); site = Site(); site.series["page/landing/2"] = []
kakao_events.remember(collect(site, now=at(2, 7)))
site.series["page/landing/2"] = [102]; site.calls = []
assert [e.title for e in collect(site, now=at(2, 8))] == ["미구독작"] and site.series_calls() == ["page/landing/2"], site.series_calls()
site.series["page/landing/1"] = [101, 999, 102]; site.calls = []
assert "미구독작" in [e.title for e in collect(site, now=at(3, 7)) if e.event_title == "구독작 기획전"] and "page/landing/1" in site.series_calls()
print("10) 캐시는 하루 OK")

# Scenario: 작품 모음 하나를 못 받으면 받은 것은 보내되 그날을 끝내지 않고, 10분 뒤 실패했던 것만 다시 받아 알린다
for attached in (False, True):
    reset([{"start_hour": 23, "start_minute": 0, "end_hour": 6, "end_minute": 0, "days": []}] if attached else ()); sent.clear()
    discord_notify.send_webhook_notification = discord_fake(sent)
    site = Site(); site.broken = {"page/landing/2"}; report_job.aiohttp.ClientSession = lambda *a, **k: site
    if attached: run(report_job.send_batch_report("2026-11-02T00:00:00+00:00", now=at(2, 9)))
    else: run(report_tick._event_step(at(2, 9)))
    assert "구독작" in sent[-1] and "미구독작" not in sent[-1] and not kakao_events.SCHEDULE.is_done(at(2, 9)), (attached, sent)
    assert not kakao_events.SCHEDULE.standalone_due(at(2, 9, 5)), "10분 뒤에 다시"
    site.broken = set(); site.calls = []; sent.clear()
    run(report_tick._event_step(at(2, 9, 10)))
    assert len(sent) == 1 and "(1)" in sent[0] and "미구독작" in sent[0] and site.series_calls() == ["page/landing/2"], (attached, sent, site.series_calls())
    assert kakao_events.SCHEDULE.is_done(at(2, 9, 10))
print("11) 일부 실패 OK")


# Scenario: 작품 모음 하나가 계속 실패해도 하루 4번(처음 + 재시도 3번)까지만 확인하고 그날을 마감한다 — 다음 날 다시 확인한다
reset(); sent.clear(); discord_notify.send_webhook_notification = discord_fake(sent)
site = Site(); site.broken = {"page/landing/2"}; report_job.aiohttp.ClientSession = lambda *a, **k: site
tried = []
for minute in (0, 10, 20, 30, 40, 50):
    before = len(site.calls); run(report_tick._event_step(at(2, 7, minute))); tried.append(len(site.calls) > before)
assert tried == [True, True, True, True, False, False] and kakao_events.SCHEDULE.is_done(at(2, 8)) and len(sent) == 2 and "일부 작품 모음" in sent[1], (tried, sent)  # 새 사유의 실패는 한 번만 알린다(재시도에서 반복하지 않는다)
before = len(site.calls); run(report_tick._event_step(at(3, 7))); assert len(site.calls) > before and not kakao_events.SCHEDULE.is_done(at(3, 7))
print("12) 재확인 한도 OK")
