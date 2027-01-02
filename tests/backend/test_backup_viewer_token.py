"""웹툰 뷰어 서버 연동 토큰(viewer_scan_token)은 이 환경의 키로 암호화한 비밀값이라 다른 비밀값처럼 다룬다:
백업에 넣지 않고, 복원해도 지금 값을 지우거나 바꾸지 않으며, 백업 파일 안에 들어 있어도 무시한다. 새 환경이면 다시 입력할 항목으로 알려 준다."""
import json

from app import db, repository
from app.core import backup_restore
from app.viewer import viewer_scan
from app.config import get_settings
db.get_connection()

TOKEN = "VIEWER-TOKEN-unique-7d41c"

# Given 뷰어 서버 스캔 연동이 켜져 있고 토큰이 저장돼 있다
viewer_scan.set_config(enabled=True, token=TOKEN)
repository.set_setting("webtoon_server_url", "https://viewer.example.com")
stored = repository.get_setting(viewer_scan.TOKEN_KEY)
assert stored and viewer_scan.get_token() == TOKEN

# Scenario 1: When 백업하면 Then 토큰(암호문이든 원문이든)이 들어가지 않고, 다른 연동 설정은 들어간다
backup = repository.export_all()
text = json.dumps(backup, ensure_ascii=False)
keys = {r["key"] for r in backup["settings"]}
assert viewer_scan.TOKEN_KEY not in keys and stored not in text and TOKEN not in text, keys
assert viewer_scan.ENABLED_KEY in keys and "webtoon_server_url" in keys
print("1) 백업에서 제외 OK")

# Scenario 2: When 같은 환경에서 복원하면 Then 지금 토큰이 그대로 남는다(백업 파일에 다른 값이 끼어 있어도 무시)
tampered = json.loads(json.dumps(backup))
tampered["settings"].append({"key": viewer_scan.TOKEN_KEY, "value": "바꿔치기한값"})
report = backup_restore.restore_backup(tampered, get_settings())
assert viewer_scan.get_token() == TOKEN and repository.get_setting(viewer_scan.TOKEN_KEY) == stored
assert not any("연동 토큰" in item for item in report["reenter"]), report["reenter"]                 # 이미 있으니 다시 입력 안내 없음
print("2) 복원해도 지금 토큰 유지 OK")

# Scenario 3: Given 새 환경(토큰 없음) When 연동이 켜진 백업을 복원하면 Then 연동 토큰을 다시 입력하라고 알려 준다
repository.set_setting(viewer_scan.TOKEN_KEY, None)
report = backup_restore.restore_backup(backup, get_settings())
assert viewer_scan.is_enabled() and viewer_scan.get_token() == ""
assert any("연동 토큰" in item for item in report["reenter"]), report["reenter"]
print("3) 새 환경 다시 입력 안내 OK")

# Scenario 4: Given 연동이 꺼진 백업 When 복원하면 Then 토큰 안내는 없다
viewer_scan.set_config(enabled=False)
report = backup_restore.restore_backup(repository.export_all(), get_settings())
assert not any("연동 토큰" in item for item in report["reenter"]), report["reenter"]
print("4) 연동 꺼짐이면 안내 없음 OK")
print("ALL OK")
