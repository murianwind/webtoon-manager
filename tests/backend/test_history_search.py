"""통합 이력의 검색·필터 — 실행 이력은 작업 종류·결과·로그 내용(한글 포함)으로, 아카이빙 이력은 작품/파일 이름과 날짜 기간(한국 시간)으로 걸러 볼 수 있다.
조건이 없으면 지금까지와 같다(실행 이력은 작업·구분마다 10건). 조건이 있으면 저장된 기록 전부에서 찾는다."""
import asyncio
import json
import time

import httpx

from app import db, repository

db.get_connection()
import app.main as m


def client_get(path, **params):
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
            return await c.get(path, params=params)
    return asyncio.run(go())


def history(**params):
    response = client_get("/api/jobs/history", **params)
    assert response.status_code == 200, (params, response.status_code, response.text)
    return response.json()


def add_run(job, n, status="success", trigger="scheduled", log=()):
    at = f"2026-12-01T00:{n:02d}:00+00:00"
    repository.add_job_history(job, at, at, status, [f"{at} — {line}" for line in log], trigger)


# ── 1. 실행 이력: 작업 종류·결과·구분 (AC-001-F1, F2, F3, C1) ──
for i in range(30):
    add_run("kakao_event", i, trigger="manual", log=["이벤트 없음"])
add_run("download", 40, status="error", log=["[무적자] 처리 중 오류: Timeout", "카카오페이지 다운로드 시작"])
add_run("download", 41, status="success", log=["[다른 작품] 3화 받음"])
add_run("download", 42, status="error", trigger="manual", log=["[무적자] 실패"])
add_run("archive", 43, log=["[ABC Toon] 2개 이동"])

assert sum(r["job_name"] == "kakao_event" for r in history()) == 10, "조건이 없으면 작업·구분마다 10건 그대로"
got = history(job_name="kakao_event")
assert len(got) == 30 and {r["job_name"] for r in got} == {"kakao_event"}, len(got)
assert [r["started_at"] for r in got] == sorted((r["started_at"] for r in got), reverse=True), "최신순"
got = history(job_name="download", status="error", trigger_type="scheduled")
assert [(r["job_name"], r["status"], r["trigger_type"]) for r in got] == [("download", "error", "scheduled")], got
assert client_get("/api/jobs/history", status="oops").status_code == 422
assert sum(r["job_name"] == "kakao_event" for r in history(trigger_type="manual")) == 30, "구분만 골라도 저장된 기록 전부"
print("1) 작업·결과·구분 OK")

# ── 2. 실행 이력: 로그 내용 검색 (AC-002-F1) — 한글, 대소문자 무시, 시각은 검색 대상이 아니다 ──
got = history(search="무적자")
assert sorted((r["job_name"], r["trigger_type"]) for r in got) == [("download", "manual"), ("download", "scheduled")], got
assert [r["job_name"] for r in history(search="abc toon")] == ["archive"]
assert history(search="2026-12-01") == [], "로그 줄 앞의 시각은 검색하지 않는다"
assert history(search="없는 말") == []
assert len(history(search="  무적자  ")) == 2, "앞뒤 공백은 무시"
assert [r["status"] for r in history(search="무적자", trigger_type="manual")] == ["error"]
assert len(history(search="이벤트 없음")) == 30, "검색도 저장된 기록 전부에서"
print("2) 로그 검색 OK")

# ── 3. 응답 시간 (AC-002-Q1): 1,000건 × 300줄 ──
line = "2026-12-01T00:00:00+00:00 — [작품] 회차를 확인했습니다"
blob = json.dumps([line] * 300)
with db.write_transaction() as conn:
    conn.executemany(
        "INSERT INTO job_history (job_name, started_at, finished_at, status, log, trigger_type) VALUES (?, ?, ?, 'success', ?, 'scheduled')",
        [(f"bulk{i // 30}", f"2026-11-01T{i % 24:02d}:00:00+00:00", "2026-11-01T00:00:00+00:00", blob) for i in range(1000)],
    )
start = time.perf_counter()
assert history(search="찾을 수 없는 말") == []
elapsed = time.perf_counter() - start
assert elapsed < 2.0, f"검색 {elapsed:.2f}초"
print(f"3) 응답 시간 OK ({elapsed:.2f}초)")


assert client_get("/api/archive/history").json()["oldest_date"] is None, "기록이 없으면 없음"

# ── 4. 아카이빙 이력: 이름 검색 (AC-003-F1) ──
def archive(title, file_name, at, status="success"):
    with db.write_transaction() as conn:
        conn.execute(
            "INSERT INTO archive_history (title_id, title_name, file_name, archived_at, trigger_type, status, error_msg) VALUES ('t', ?, ?, ?, 'manual', ?, '')",
            (title, file_name, at, status),
        )


def archived(**params):
    response = client_get("/api/archive/history", **params)
    assert response.status_code == 200, (params, response.status_code, response.text)
    return response.json()


def names(body):
    return [i["file_name"] for i in body["items"]]


# 한국 시간 2026-12-10 기준: 오늘 10일, 어제 9일, 2일 전 8일, 3일 전 7일, 4일 전 6일. KST 00:00 = 전날 15:00 UTC
archive("무적자", "today.zip", "2026-12-09T15:00:00+00:00")             # 10일 00:00 KST
archive("무적자", "yesterday_late.zip", "2026-12-09T14:59:59.999999+00:00")  # 9일 23:59 KST
archive("무적자", "yesterday_early.zip", "2026-12-08T15:00:00+00:00", "failed")  # 9일 00:00 KST
archive("다른작품", "two.zip", "2026-12-08T03:00:00+00:00")             # 8일
archive("다른작품", "three.zip", "2026-12-07T03:00:00+00:00")           # 7일
archive("다른작품", "four_100%.zip", "2026-12-06T03:00:00+00:00")       # 6일

assert names(archived(search="무적")) == ["today.zip", "yesterday_late.zip", "yesterday_early.zip"]
assert names(archived(search="two")) == ["two.zip"], "파일 이름으로도"
assert names(archived(search="100%")) == ["four_100%.zip"] and names(archived(search="%")) == ["four_100%.zip"], "%는 글자 그대로"
assert names(archived(search="_")) == ["yesterday_late.zip", "yesterday_early.zip", "four_100%.zip"], "_도 글자 그대로"
print("4) 이름 검색 OK")

# ── 5. 아카이빙 이력: 날짜 기간 (AC-003-F2, F3, F4) — 한국 시간, 시작일·종료일 포함 ──
assert names(archived(date_from="2026-12-07", date_to="2026-12-08")) == ["two.zip", "three.zip"]
assert names(archived(date_from="2026-12-09", date_to="2026-12-09")) == ["yesterday_late.zip", "yesterday_early.zip"]
assert names(archived(date_from="2026-12-10")) == ["today.zip"]
assert names(archived(date_to="2026-12-06")) == ["four_100%.zip"]
body = archived(date_from="2026-12-09", date_to="2026-12-10", status="failed", search="무적")
assert names(body) == ["yesterday_early.zip"] and body["total"] == 1, body
assert client_get("/api/archive/history", date_from="2026-12-09", date_to="2026-12-08").status_code == 400
assert client_get("/api/archive/history", date_from="어제").status_code == 422
for i in range(35):
    archive("쪽나눔", f"p{i:02d}.zip", f"2026-12-03T01:00:{i:02d}+00:00")
body = archived(search="쪽나눔", date_from="2026-12-03", date_to="2026-12-03", page=2)
assert body["total"] == 35 and len(body["items"]) == 5, (body["total"], len(body["items"]))
assert archived()["total"] == 41, "조건이 없으면 전부"
assert archived(search="없는 말")["oldest_date"] == "2026-12-03", "조건과 상관없이 남아 있는 가장 오래된 기록의 한국 날짜"
print("5) 날짜 기간 OK")
