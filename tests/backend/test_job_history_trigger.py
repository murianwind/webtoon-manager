"""통합 이력 — 실행 이력(job_history)에 "정기/수동" 구분(trigger_type)을 남기고, 정기와 수동이 같이 쓰던 작업(지금은 아카이빙)은 실시간 상태 칸도 둘로 나눈다.
- 정기 실행: 상태 칸 "archive", 이력 구분 scheduled / 수동 실행: 상태 칸 "archive_manual", 이력 이름은 같은 "archive"(구분만 manual)
- 수동 전용 작업(manual/registry/metadata_sync/bulk_move/subscription)은 구분이 항상 manual, 아직 나누지 않은 작업(download 등)은 구분 없음("")
- 이력 목록: 구분으로 거를 수 있고, 한 작업의 정기 기록과 수동 기록은 서로의 보관 한도(30건)/표시 한도를 밀어내지 않는다
- 앱 시작 때 복원: 수동 칸은 그 작업의 마지막 수동 실행으로만 채운다(정기 실행이나 구분 없는 옛 기록은 수동 칸에 넣지 않는다)"""
from app import db, repository
from app.core import job_status
db.get_connection()

rows = lambda **kw: repository.list_job_history(50, **kw)
T = lambda n: f"2026-12-0{n}T01:00:00+00:00"

# Scenario 1: 저장소 — 구분을 저장하고 돌려주며, 구분 없이 저장하면 ""(옛 기록과 같다)
repository.add_job_history("archive", T(1), T(1), "success", ["정기 로그"], trigger_type=repository.JOB_TRIGGER_SCHEDULED)
repository.add_job_history("archive", T(2), T(2), "error", ["수동 로그"], trigger_type=repository.JOB_TRIGGER_MANUAL)
repository.add_job_history("download", T(3), T(3), "success", ["구분 없음"])
by_name = {(r["job_name"], r["trigger_type"]): r for r in rows()}
assert set(by_name) == {("archive", "scheduled"), ("archive", "manual"), ("download", "")}, set(by_name)
assert by_name[("archive", "manual")]["log"] == ["수동 로그"] and by_name[("archive", "manual")]["status"] == "error"
print("1) 구분 저장/조회 OK")

# Scenario 2: 구분으로 거르기 — 정기만 / 수동만 / 전체
assert {(r["job_name"], r["trigger_type"]) for r in rows(trigger_type="scheduled")} == {("archive", "scheduled")}
assert {(r["job_name"], r["trigger_type"]) for r in rows(trigger_type="manual")} == {("archive", "manual")}
assert len(rows()) == 3 and len(rows(trigger_type=None)) == 3
try: rows(trigger_type="weird"); raise AssertionError("모르는 구분은 거절해야 한다")
except ValueError: pass
try: repository.add_job_history("archive", T(1), T(1), "success", [], trigger_type="weird"); raise AssertionError("모르는 구분은 저장 거절")
except ValueError: pass
print("2) 구분 필터 OK")

# Scenario 3: 보관 한도(작업당 30건)와 표시 한도(작업당 N건)는 정기/수동을 따로 센다 — 수동을 많이 눌러도 정기 기록이 밀려나지 않는다
repository.clear_job_history()
repository.add_job_history("archive", "2026-11-01T00:00:00+00:00", "2026-11-01T00:00:00+00:00", "success", ["가장 오래된 정기"], trigger_type="scheduled")
for i in range(35):
    repository.add_job_history("archive", f"2026-12-01T00:{i:02d}:00+00:00", f"2026-12-01T00:{i:02d}:00+00:00", "success", [f"수동{i}"], trigger_type="manual")
assert [r["log"] for r in rows(trigger_type="scheduled")] == [["가장 오래된 정기"]], "수동 35건이 정기 기록을 밀어내면 안 된다"
assert len(rows(trigger_type="manual")) == 30, "수동은 30건까지만 보관"
shown = repository.list_job_history(10)
assert len([r for r in shown if r["trigger_type"] == "manual"]) == 10 and len([r for r in shown if r["trigger_type"] == "scheduled"]) == 1, "표시 한도도 구분별로 센다"
print("3) 보관/표시 한도 구분별 OK")

# Scenario 4: job_status — 어떤 칸이 어떤 이력 이름/구분으로 남는가
repository.clear_job_history()
def run(name, ok=True):
    job_status.start(name); job_status.log_line(name, f"{name} 로그"); job_status.finish(name, success=ok)
    return repository.list_job_history(50)[0]
r = run("archive");        assert (r["job_name"], r["trigger_type"], r["status"]) == ("archive", "scheduled", "success"), r
r = run("archive_manual", ok=False); assert (r["job_name"], r["trigger_type"], r["status"]) == ("archive", "manual", "error") and "archive_manual 로그" in r["log"][0], r
for name in ("manual", "registry", "metadata_sync", "bulk_move"):
    r = run(name); assert (r["job_name"], r["trigger_type"]) == (name, "manual"), (name, r)
r = run("download");      assert (r["job_name"], r["trigger_type"]) == ("download", "scheduled"), r
r = run("download_manual"); assert (r["job_name"], r["trigger_type"]) == ("download", "manual"), r
r = run("viewer_server"); assert (r["job_name"], r["trigger_type"]) == ("viewer_server", ""), "나누지 않은 작업은 구분 없음: %s" % r
print("4) 상태 칸 → 이력 이름/구분 OK")

# Scenario 5: record_event도 같은 규칙 — 구독/작가 등록은 수동, 아카이빙(정기 칸 이름)은 정기, 웹툰 서버 연동은 구분 없음
repository.clear_job_history()
for name in ("subscription", "archive", "viewer_server"):
    job_status.record_event(name, ["한 건"], success=True)
got = {r["job_name"]: r["trigger_type"] for r in repository.list_job_history(50)}
assert got == {"subscription": "manual", "archive": "scheduled", "viewer_server": ""}, got
print("5) record_event 구분 OK")

# Scenario 6: 실시간 상태 칸 — 아카이빙은 정기/수동 두 칸, 서로의 로그가 섞이지 않는다
snap = job_status.snapshot
assert "archive" in snap() and "archive_manual" in snap()
job_status.start("archive"); job_status.log_line("archive", "정기 줄"); job_status.start("archive_manual"); job_status.log_line("archive_manual", "수동 줄")
assert [l.split(" — ", 1)[1] for l in snap()["archive"]["log"]] == ["정기 줄"] and [l.split(" — ", 1)[1] for l in snap()["archive_manual"]["log"]] == ["수동 줄"]
job_status.finish("archive", True); job_status.finish("archive_manual", True)
print("6) 상태 칸 분리 OK")

# Scenario 7: 앱 시작 때 복원 — 수동 칸은 마지막 "수동" 기록으로만 채운다
def reset_slots():
    for name in job_status._statuses: job_status._statuses[name] = job_status._JobStatus()
repository.clear_job_history()
repository.add_job_history("archive", T(1), T(1), "success", ["옛 기록(구분 없음)"])                                # 구분이 없던 옛 정기/수동 기록 — 수동 칸에 넣지 않는다
repository.add_job_history("archive", T(2), T(2), "error", ["정기 실패"], trigger_type="scheduled")                  # 정기 기록 — 수동 칸에 넣지 않는다
reset_slots(); job_status.restore_last_runs()
assert snap()["archive_manual"]["status"] == "idle" and snap()["archive_manual"]["log"] == [], "정기/옛 기록으로 수동 칸을 채우면 안 된다"
repository.add_job_history("archive", T(3), T(3), "error", ["수동 실패"], trigger_type="manual")
repository.add_job_history("archive", T(4), T(4), "success", ["더 최근 수동 성공"], trigger_type="manual")
repository.add_job_history("archive", T(5), T(5), "success", ["가장 최근이지만 정기"], trigger_type="scheduled")
reset_slots(); job_status.restore_last_runs()
assert snap()["archive_manual"]["status"] == "success" and snap()["archive_manual"]["log"] == ["더 최근 수동 성공"], snap()["archive_manual"]
assert snap()["archive"]["status"] == "idle" and snap()["archive"]["log"] == [], "정기 칸은 수동 화면이 보지 않으니 복원하지 않는다"
repository.add_job_history("registry", T(1), T(1), "error", ["재동기화 실패"], trigger_type="manual")
repository.add_job_history("viewer_server", T(1), T(1), "success", ["구분 없는 작업"])
reset_slots(); job_status.restore_last_runs()
assert snap()["registry"]["status"] == "error" and snap()["viewer_server"]["status"] == "success", "수동 전용/나누지 않은 작업은 예전처럼 복원"
print("7) 복원 규칙 OK")
print("ALL PASS")
