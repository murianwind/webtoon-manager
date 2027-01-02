"""실행 이력의 "처리 내용 있음/없음" — 각 작업이 남기는 로그 문장으로 정하고(예전 기록도 같은 규칙), 있음이면 무엇을 처리했는지 적은 줄을 함께 돌려준다.
카카오 이벤트 알림·리포트·전체목록 알림·신작 스캔은 무엇을 보냈는지/찾았는지를 로그에 남긴다."""
import asyncio

import httpx

from app import db, repository
from app.core import job_outcome, job_status
from app.notify import kakao_events, kakao_notices
from app.subscription import new_episode_watch, tracker
from app.scheduler import discovery_job, report_job
from app.scheduler.report_message import report_log_lines

db.get_connection()
import app.main as m


def kind(job, *messages):
    return job_outcome.classify(job, [f"2026-12-01T00:00:00+00:00 — {msg}" for msg in messages])[0]


# ── 1. 작업별 판단 (지금 남아 있는 로그 문장 그대로) ──
CASES = [
    ("download", "yes", ["다운로드 스캔 시작 — 구독 중인 네이버 웹툰 2개", "[작품] 5화 완료 (압축 후 폴더 삭제)", "다운로드 스캔 종료"]),
    ("download", "yes", ["[작품] 3번 회차 받음 (a.zip)", "카카오페이지 다운로드 요약 — 작품 1개 / 받음 1회차"]),
    ("download", "yes", ["[작품] 5화 다운로드 실패 — 다음 실행에서 재시도", "다운로드 스캔 종료"]),
    ("download", "yes", ["[작품] 처리 중 오류: Timeout", "다운로드 스캔 종료"]),
    ("download", "none", ["다운로드 스캔 시작 — 구독 중인 네이버 웹툰 2개", "카카오페이지 다운로드 요약 — 작품 3개 / 받음 0회차 / 오류 0개", "다운로드 스캔 종료"]),
    ("download", "none", ["이미 실행 중이거나 대기 중인 다운로드(수동 실행 또는 이전 정기 실행)가 있어 이번 정기 실행은 건너뜁니다 (중복 실행 방지)"]),
    ("download", "", ["받은 회차 기록 만들기(카카오페이지) — 알 수 없음"]),
    ("manual", "yes", ["✅ 5화 \"제목\" 완료 (압축 후 폴더 삭제)", "수동 다운로드 종료"]),
    ("manual", "yes", ["✅ 7번 회차 완료 (a.zip)"]),
    ("manual", "yes", ["✅ 5화 \"그 \"날\"\" 완료 (압축 후 폴더 삭제)", "수동 다운로드 종료"]),
    ("manual", "yes", ["❌ 6화 \"\"인용\" 제목\" 다운로드 실패 — 시간 초과", "수동 다운로드 종료"]),
    ("manual", "none", ["5화: 유료/잠김 — 건너뜀", "수동 다운로드 종료"]),
    ("manual", "none", ["[작품] 받음 0개(그 중 다시 받아 교체 0개) / 실패 0개 / 잠겨서 건너뜀 2개"]),
    ("discovery", "yes", ["미구독 작가 신작 스캔 완료 (2건 추가)"]),
    ("discovery", "yes", ["▸ 신작 자동 추가: 새 작품 (1)"]),
    ("discovery", "yes", ["[카카오/작가] 신작 자동 추가: 새 작품 (id=1)"]),
    ("discovery", "yes", ["완결 확인 알림 1건 전송"]),
    ("discovery", "none", ["썸네일 3개 채움", "미구독 작가 신작 스캔 완료 (0건 추가)", "구독해제/제외됨 10개 정보 갱신 완료", "구독해제 웹툰 새 에피소드 0건 알림",
                           "[카카오/작가] 작품: 완결작이라 건너뜀", "카카오웹툰 신작 0건 자동 추가", "완결 확인 알림 0건 전송"]),
    ("quick_scan", "yes", ["빠른 상태 스캔 완료 — 확인 10개: 요일 새로 알아냄 2개, 새로 완결·서비스 종료·판매 중지 0개, 확인 실패 0개"]),
    ("quick_scan", "none", ["빠른 상태 스캔 완료 — 확인 10개: 요일 새로 알아냄 0개, 새로 완결·서비스 종료·판매 중지 0개, 확인 실패 1개"]),
    ("quick_scan", "none", ["확인할 작품이 없습니다"]),
    ("report", "yes", ["리포트 발송 완료 (성공 2건, 실패 0건)"]),
    ("report", "yes", ["웹툰 전체목록 알림 발송 완료 (신규 웹툰 1개, 새 에피소드 0개)"]),
    ("report", "none", ["발송할 내용 없음 (다운로드 기록도, 새 에피소드도 없음)"]),
    ("report", "none", ["회차가 늘지 않는 웹툰 알림: 알릴 작품이 없습니다"]),
    ("report", "", ["오류: 전송 실패"]),
    ("kakao_event", "yes", ["다운로드 리포트에 실어 보냈습니다 (1건)"]),
    ("kakao_event", "yes", ["이벤트 알림 발송 완료 (2건)"]),
    ("kakao_event", "yes", ["카카오 웹툰 이벤트 알림 발송 완료 (2건)"]),
    ("kakao_event", "none", ["새 이벤트가 없습니다"]),
    ("kakao_event", "", ["이벤트 알림 실패: 목록을 받지 못했습니다"]),
    ("kakao_gift", "yes", ["[작품] 선물 2장을 받았습니다", "선물 받기 완료 — 받음 1건 / 실패 0건"]),
    ("kakao_gift", "none", ["구독 중인 작품에 받을 선물이 없습니다"]),
    ("archive", "yes", ["[작품] 이동 완료: 0001.zip", "지정 웹툰 1개 파일 이동 완료"]),
    ("archive", "yes", ["[작품] 이동 실패: 0001.zip — 오류"]),
    ("archive", "yes", ["지정 웹툰 10개 파일 이동 완료"]),
    ("archive", "none", ["지정 웹툰 0개 파일 이동 완료"]),
    ("bulk_move", "none", ["완료 — 0개 파일 이동"]),
    ("registry", "yes", ["0개 웹툰 처리 완료, 카카오 5개 처리 완료"]),
    ("registry", "none", ["동기화 대상 웹툰이 없습니다", "0개 웹툰 처리 완료"]),
    ("metadata_sync", "yes", ["3개 웹툰 정리 완료"]),
    ("metadata_sync", "none", ["0개 웹툰 정리 완료"]),
    ("subscription", "yes", ["[네이버] 작품 — 구독"]),
    ("viewer_server", "yes", ["[로컬] 스캔 완료"]),
    ("새작업", "", ["아무 줄"]),
]
for job, expected, messages in CASES:
    assert kind(job, *messages) == expected, (job, expected, messages, kind(job, *messages))
result, highlights = job_outcome.classify("kakao_event", ["t — ▸ [구독중] 작품 · 이벤트", "t — 이벤트 알림 발송 완료 (1건)", "t — 딴 줄"])
assert result == "yes" and highlights == ["t — ▸ [구독중] 작품 · 이벤트", "t — 이벤트 알림 발송 완료 (1건)"], highlights
print(f"1) 판단 {len(CASES)}건 OK")


# ── 2. 조회 API: result 필터(저장된 기록 전부), 항목의 result/highlights ──
def add(job, n, message):
    at = f"2026-12-01T00:{n:02d}:00+00:00"
    repository.add_job_history(job, at, at, "success", [f"{at} — {message}"], "scheduled")


add("kakao_event", 0, "다운로드 리포트에 실어 보냈습니다 (1건)")
for i in range(1, 15):
    add("kakao_event", i, "새 이벤트가 없습니다")
add("report", 20, "발송할 내용 없음 (다운로드 기록도, 새 에피소드도 없음)")


def history(**params):
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
            return await c.get("/api/jobs/history", params=params)
    response = asyncio.run(go())
    assert response.status_code in (200, 422), response.text
    return response.json() if response.status_code == 200 else response.status_code


got = history(result="yes")
assert [(r["job_name"], r["result"]) for r in got] == [("kakao_event", "yes")] and got[0]["highlights"], got  # 최근 10건 밖의 기록도
assert len(history(result="none")) == 15
assert len(history(result="none", job_name="report")) == 1
assert history(result="oops") == 422
assert history(job_name="report")[0]["result"] == "none"
print("2) 조회 API OK")


# ── 3. 보낸 이벤트 내용 ──
events = [kakao_events.Event("k1", "구독중", "작품A", "3다무 이벤트", "이용권 3장", "u"), kakao_events.Event("k2", "미구독", "작품B", "작품B", "캐시 지급", "u")]
outcome = kakao_notices.event_outcome(2, True, events=events)
assert outcome.lines == ["▸ [구독중] 작품A · 3다무 이벤트 · 이용권 3장", "▸ [미구독] 작품B · 캐시 지급", "이벤트 알림 발송 완료 (2건)"], outcome.lines


async def fake_collect(session, timeout, **_):
    return events, True


async def fake_send(session, message):
    return None


kakao_events.collect = fake_collect
report_job._send_or_raise = fake_send
job_status.start("kakao_event")
sent = asyncio.run(report_job.send_new_events(__import__("datetime").datetime.now(__import__("datetime").timezone.utc), "kakao_event"))
assert sent == (events, True), sent
assert [line.split(" — ", 1)[1] for line in job_status.snapshot()["kakao_event"]["log"]][:2] == outcome.lines[:2]
print("3) 이벤트 내용 OK")

# ── 4. 리포트·전체목록 알림 내용 ──
rows = [{"platform": "naver", "title_name": "작품A", "episode_no": 5, "status": "success"}, {"platform": "naver", "title_name": "작품A", "episode_no": 6, "status": "success"},
        {"platform": "kakao", "title_name": "작품B", "episode_no": 2, "status": "failed"}]
assert report_log_lines(rows=rows, naver_new=[("1", "신작N")], kakao_new=[(2, "신작K")], naver_episodes=[("3", "미구독N", 7)], kakao_episodes=[(4, "미구독K", "u")],
                        stalled=[{"title": "멈춤", "count": 3, "days": 30}]) == [
    "▸ [네이버] 작품A: 5화, 6화 받음", "▸ [카카오] 작품B: 2화 실패", "▸ [네이버] 신규 웹툰: 신작N", "▸ [카카오] 신규 웹툰: 신작K",
    "▸ [네이버] 새 에피소드: 미구독N", "▸ [카카오] 새 에피소드: 미구독K", "▸ [카카오] 회차가 늘지 않음: 멈춤 (3화, 30일째)"]
assert report_log_lines() == []
print("4) 리포트 내용 OK")


# ── 5. 신작 스캔이 찾은 작품 이름 ──
async def noop(*a, **k):
    return 0


async def none(*a, **k):
    return None


async def added(*a, **k):
    return ["- 작가 신작 (`11`)"]


async def tagged(*a, **k):
    return ["- 태그 신작 (`12`) [태그: 개그]"]


async def empty(*a, **k):
    return []


for name, fn in (("exclude_auto_added_daily_plus", empty), ("backfill_missing_thumbnails", noop), ("scan_subscriptions_for_updates", added),
                 ("discover_titles_for_unlinked_watched_authors", empty), ("scan_curation_tags", tagged), ("refresh_inactive_metadata", noop)):
    setattr(tracker, name, fn)
new_episode_watch.run = noop
discovery_job._notify_newly_finished = none
job_status.start("discovery")
asyncio.run(discovery_job._run_discovery_job_impl("discovery"))
messages = [line.split(" — ", 1)[1] for line in job_status.snapshot()["discovery"]["log"]]
assert "▸ 신작 자동 추가: 작가 신작 (`11`)" in messages and "▸ 신작 자동 추가: 태그 신작 (`12`) [태그: 개그]" in messages, messages
print("5) 신작 이름 OK")
