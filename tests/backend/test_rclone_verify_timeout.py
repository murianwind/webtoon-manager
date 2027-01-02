"""올라간 파일 크기 확인(app/archiver/rclone_client.move_file_to_remote)이 느린 원격에서 시간 초과로 쉽게 포기하지 않는지 — 실제로 파일은 올라갔는데 작품 폴더 목록 조회가 30초를 넘겨 실패로 기록된 일이 있었다.
규칙: 확인 조회만 긴 대기(120초)를 쓰고, 시간 초과일 때만 최대 3번 확인한다. 끝내 못 하면 원본을 그대로 두고 "확인 시간 초과"로 구분해 알린다(크기가 다르다는 말과 섞지 않는다).
subprocess.run을 가짜로 바꿔서 실제 rclone 없이 확인한다.
"""
import json
import subprocess
import tempfile
from pathlib import Path

from app.archiver import rclone_client as rc

CONFIG = "/cfg/rclone.conf"
calls, script, sleeps = [], [], []


class Done:
    def __init__(self, stdout, stderr, code): self.stdout, self.stderr, self.returncode = stdout, stderr, code


def fake_run(cmd, **kwargs):
    calls.append((cmd, kwargs))
    stdout, stderr, code, exc = script.pop(0)
    if exc: raise exc
    return Done(stdout, stderr, code)


ok_ = lambda stdout="": (stdout, "", 0, None)
bad_ = lambda stderr="fail": ("", stderr, 1, None)
slow_ = lambda: ("", "", 0, subprocess.TimeoutExpired("rclone", 30))   # rclone 응답이 시간 안에 오지 않음
def listing(*entries): return ok_(json.dumps([{"Name": n, "Size": s, "IsDir": False} for n, s in entries]))
rc.subprocess.run = fake_run
rc.time.sleep = lambda seconds: sleeps.append(seconds)   # 재확인 사이의 쉬는 시간을 실제로 기다리지 않는다

work = Path(tempfile.mkdtemp()); data = b"x" * 10
def make_local():
    f = work / "1.zip"; f.write_bytes(data); return f
def upload(f): rc.move_file_to_remote(CONFIG, str(f), "od", "웹툰/작품", "0001.zip")
def names_of(): return [c[0][3] for c in calls]
def raises(fn, *args):
    try: fn(*args)
    except rc.RcloneError as e: return e
    raise AssertionError("RcloneError가 나야 한다")
def reset(*steps): script[:] = list(steps); calls.clear(); sleeps.clear()

# Scenario 1: 확인 조회가 한 번 시간 초과여도 다시 확인해서 올라간 것이 맞으면 성공(원본 삭제)
f = make_local(); reset(ok_(), slow_(), listing(("0001.zip", 10))); upload(f)
assert names_of() == ["copyto", "lsjson", "lsjson"] and not f.exists(), (names_of(), f.exists())
assert len(sleeps) == 1 and sleeps[0] > 0, "재확인 사이에는 잠깐 쉰다: %s" % sleeps
print("1) 시간 초과 뒤 재확인 성공 OK")

# Scenario 2: 확인 조회만 120초를 기다린다(복사 1800초, 다른 가벼운 조회는 기존 30초 그대로)
f = make_local(); reset(ok_(), listing(("0001.zip", 10))); upload(f)
assert calls[0][1]["timeout"] == 1800 and calls[1][1]["timeout"] == 120, [c[1]["timeout"] for c in calls]
reset(listing(("a.zip", 0)), ok_()); assert rc.delete_empty_file(CONFIG, "od", "x", "a.zip") is True and calls[0][1]["timeout"] == 30, "다른 호출의 대기 시간은 바뀌지 않는다"
print("2) 대기 시간 OK")

# Scenario 3: 세 번 모두 시간 초과면 포기하고 원본은 그대로 — 메시지는 "확인 시간 초과"이고 크기가 다르다는 말이 아니다
f = make_local(); reset(ok_(), slow_(), slow_(), slow_()); error = raises(upload, f); message = str(error)
assert names_of() == ["copyto", "lsjson", "lsjson", "lsjson"] and f.read_bytes() == data, (names_of(), f.exists())
assert "시간 초과" in message and "3번" in message and "원본을 그대로" in message and "크기가 원본과 다릅니다" not in message, message
print("3) 끝내 시간 초과 OK")

# Scenario 4: 시간 초과가 아닌 오류(인증 등)는 다시 해도 소용없으니 한 번만 확인하고 바로 실패, 원본 그대로
f = make_local(); reset(ok_(), bad_("denied")); message = str(raises(upload, f))
assert names_of() == ["copyto", "lsjson"] and "denied" in message and f.read_bytes() == data and not sleeps, (names_of(), message)
print("4) 시간 초과가 아닌 오류는 재확인하지 않음 OK")

# Scenario 5: 재확인에서 크기가 다르게 보이면 실패, 원본 그대로(시간 초과 뒤에도 크기 판단 기준은 같다)
f = make_local(); reset(ok_(), slow_(), listing(("0001.zip", 7))); message = str(raises(upload, f))
assert "크기가 원본과 다릅니다" in message and f.read_bytes() == data, message
print("5) 재확인 후 크기 불일치 OK")

# Scenario 6: 복사 자체가 실패했고 확인도 시간 초과면 복사 오류를 알린다(기존 동작 유지), 원본 그대로
f = make_local(); reset(bad_("401 Unauthorized"), slow_(), slow_(), slow_()); message = str(raises(upload, f))
assert "401" in message and f.read_bytes() == data, message
print("6) 복사 실패 + 확인 시간 초과 OK")
print("ALL PASS")
