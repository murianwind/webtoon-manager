"""rclone 존재 확인이 실패하면(시간 초과, 인증 오류 등) "파일 없음"으로 보지 않는다(#50) — 예전에는 모든 오류를 "없음"으로 봐서, 큰 OneDrive 폴더처럼 목록이 느리면
충돌 정책(건너뛰기/이름 바꾸기)을 무시하고 기존 보관 파일을 덮어쓴 뒤 로컬 원본을 지웠다."""
import subprocess
import tempfile
from pathlib import Path

from app.archiver import rclone_client as rc
from app.archiver import transfer

# Scenario 1: 존재 확인 — 시간 초과면 다시 확인하고(최대 3번), 끝내 못 하면 RcloneTimeoutError. 중간에 응답이 오면 그 결과를 쓴다
rc._VERIFY_RETRY_WAIT_SECONDS = 0
answers = []
def fake_run(cmd, **kw):
    a = answers.pop(0)
    if isinstance(a, Exception): raise a
    return type("R", (), {"stdout": a, "stderr": "", "returncode": 0})()
rc.subprocess.run = fake_run
answers[:] = [subprocess.TimeoutExpired("rclone", 120), '[{"Name": "a.zip", "Size": 5}]']
assert rc.file_exists("/c", "od", "x", "a.zip", ignore_empty=True) is True and answers == []
answers[:] = [subprocess.TimeoutExpired("rclone", 120)] * 3
try:
    rc.file_exists("/c", "od", "x", "a.zip"); raise AssertionError("시간 초과가 나야 한다")
except rc.RcloneTimeoutError as e:
    assert "존재 확인 시간 초과" in str(e), e
print("1) 존재 확인 재시도 OK")

# Scenario 2: 이동 — Given 목적지 존재 확인이 실패한다 When 건너뛰기 정책으로 옮기면 Then 올리지 않고 오류를 올리며 로컬 원본은 그대로다
src = Path(tempfile.mkdtemp()) / "0001 1화.zip"; src.write_bytes(b"zip")
uploaded = []
def failing_exists(*a, **k): raise rc.RcloneTimeoutError("존재 확인 시간 초과")
rc.file_exists = failing_exists
rc.move_file_to_remote = lambda *a, **k: uploaded.append(a)
try:
    transfer._move_file_to_rclone_with_conflict_policy("/c", src, "od", "보관", "skip")
    raise AssertionError("오류가 나야 한다")
except rc.RcloneError:
    pass
assert uploaded == [] and src.exists()
print("2) 확인 실패면 덮어쓰지 않음 OK")
print("ALL OK")
