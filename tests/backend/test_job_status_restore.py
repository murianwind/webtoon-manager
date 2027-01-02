"""재시작 뒤에도 수동 실행 화면에 "마지막 실행"의 결과와 로그가 남는다 — 메모리 상태가 비어 있을 때(앱 시작) 실행 이력의 가장 최근 줄로 채우고, 다음 실행을 시작하면 지운다.
이미 실행 중이거나 이번 실행 기록이 있으면 건드리지 않는다. 불러오기만 할 뿐 작업 종료 알림(리포트 등)은 일으키지 않는다."""
from app import db, repository
from app.core import job_status
db.get_connection()
import app.main as m

finished = []
job_status.add_finish_listener(finished.append)
snap = lambda name: job_status.snapshot()[name]

repository.add_job_history("archive", "2026-12-01T01:00:00+00:00", "2026-12-01T01:05:00+00:00", "success", ["a — 예전 실행"], trigger_type="manual")
repository.add_job_history("archive", "2026-12-02T01:00:00+00:00", "2026-12-02T01:05:00+00:00", "error", ["b — [작품] 이동 실패: 0002.zip — 크기 불일치"], trigger_type="manual")
repository.add_job_history("download", "2026-12-02T02:00:00+00:00", "2026-12-02T02:03:00+00:00", "success", ["c — 다운로드 완료"], trigger_type="manual")

# 1. 비어 있는 상태(idle)에서 복원하면 작업마다 가장 최근 실행이 보인다
job_status.restore_last_runs()
a = snap("archive_manual")
assert a["status"] == "error" and a["started_at"] == "2026-12-02T01:00:00+00:00" and a["finished_at"] == "2026-12-02T01:05:00+00:00" and a["log"] == ["b — [작품] 이동 실패: 0002.zip — 크기 불일치"], a
assert snap("download_manual")["status"] == "success" and snap("download")["status"] == "idle" and snap("discovery")["status"] == "idle", "이력이 없는 작업은 그대로 idle"
assert finished == [], "복원은 작업 종료 알림을 일으키지 않는다"
print("1) 마지막 실행 복원 OK")

# 2. 다음 실행을 시작하면 지난 로그는 지워진다
job_status.start("archive_manual"); assert snap("archive_manual")["status"] == "running" and snap("archive_manual")["log"] == []
print("2) 다음 실행 시작 시 지움 OK")

# 3. 실행 중이거나 이번 실행 기록이 있으면 덮어쓰지 않는다
job_status.log_line("archive_manual", "지금 실행 중")
job_status.restore_last_runs(); assert snap("archive_manual")["status"] == "running" and any("지금 실행 중" in l for l in snap("archive_manual")["log"])
job_status.finish("archive_manual", success=True); finished.clear()
job_status.restore_last_runs(); assert snap("archive_manual")["status"] == "success" and any("지금 실행 중" in l for l in snap("archive_manual")["log"]), "방금 끝난 실행을 이력으로 되돌리지 않는다"
print("3) 덮어쓰지 않음 OK")

# 3-1. 빠른 상태 스캔도 정기/수동 칸이 나뉘어 있다 — 수동 칸에는 마지막 "수동" 기록만 복원하고, 더 최근인 정기 기록이나 구분 없는 옛 기록은 쓰지 않는다
repository.add_job_history("quick_scan", "2026-12-01T01:00:00+00:00", "2026-12-01T01:05:00+00:00", "success", ["q — 수동 줄"], trigger_type="manual")
repository.add_job_history("quick_scan", "2026-12-02T00:30:00+00:00", "2026-12-02T00:35:00+00:00", "error", ["q — 정기 줄"], trigger_type="scheduled")
repository.add_job_history("quick_scan", "2026-12-03T01:00:00+00:00", "2026-12-03T01:05:00+00:00", "success", ["q — 옛 기록"])
job_status.restore_last_runs()
assert snap("quick_scan_manual")["status"] == "success" and snap("quick_scan_manual")["log"] == ["q — 수동 줄"], snap("quick_scan_manual")
assert snap("quick_scan")["status"] == "idle" and snap("quick_scan")["log"] == [], "정기 칸은 복원하지 않는다"
repository.add_job_history("discovery", "2026-12-01T02:00:00+00:00", "2026-12-01T02:05:00+00:00", "error", ["d — 수동 줄"], trigger_type="manual")
repository.add_job_history("discovery", "2026-12-02T07:00:00+00:00", "2026-12-02T07:05:00+00:00", "success", ["d — 정기 줄"], trigger_type="scheduled")
job_status.restore_last_runs()
assert snap("discovery_manual")["status"] == "error" and snap("discovery_manual")["log"] == ["d — 수동 줄"] and snap("discovery")["status"] == "idle", "신작 스캔도 수동 칸만 복원"
repository.add_job_history("report", "2026-12-01T03:00:00+00:00", "2026-12-01T03:05:00+00:00", "success", ["r — 수동 줄"], trigger_type="manual")
repository.add_job_history("report", "2026-12-02T08:00:00+00:00", "2026-12-02T08:05:00+00:00", "error", ["r — 정기 줄"], trigger_type="scheduled")
job_status.restore_last_runs()
assert snap("report_manual")["status"] == "success" and snap("report_manual")["log"] == ["r — 수동 줄"] and snap("report")["status"] == "idle", "리포트도 수동 칸만 복원"
print("3-1) 빠른 스캔/신작 스캔/리포트 수동 칸만 복원 OK")

# 4. 이력을 못 읽어도(DB 오류) 시작을 막지 않는다
orig = repository.list_job_history
repository.list_job_history = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("DB 오류"))
job_status.restore_last_runs()
repository.list_job_history = orig
print("4) 이력 읽기 실패해도 계속 OK")

# 5. 앱 시작(lifespan)에서 복원이 불린다 — 실제 서버는 lifespan을 거쳐 시작하므로 여기가 빠지면 화면은 계속 비어 보인다
from starlette.testclient import TestClient
from app.download.kakao import kakao_records
async def fake_bot(): pass
m.start_bot, m.stop_bot = fake_bot, fake_bot                                   # 네트워크로 나가는 디스코드 봇은 막는다
kakao_records.backfill_and_log = lambda settings: None
called = []
orig_restore = job_status.restore_last_runs
job_status.restore_last_runs = lambda: called.append(1)
with TestClient(m.app): pass
job_status.restore_last_runs = orig_restore
assert called == [1], "lifespan이 restore_last_runs를 부르지 않았다"
print("5) 앱 시작 시 복원 OK")
