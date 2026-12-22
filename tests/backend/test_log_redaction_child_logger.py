"""앱이 켜질 때 건 로그 마스킹이 앱 모듈(logging.getLogger(__name__))의 로그에도 적용되는지.
파이썬 로거 필터는 그 로거에 직접 남긴 기록에만 걸리고 하위 로거에서 올라온 기록에는 걸리지 않는다 — 그래서 루트 로거가 아니라 출력 핸들러에 걸어야 한다.
"""
import io
import logging

from app import db, discord_config
db.get_connection()
import app.main as m

# Given 앱의 로그 설정을 그대로 적용하고 출력을 메모리로 받는다
m._configure_logging()
out = io.StringIO()
handlers = logging.getLogger().handlers
assert handlers, "루트 핸들러가 있어야 한다"
for h in handlers:
    if isinstance(h, logging.StreamHandler):
        h.setStream(out)
discord_config.set_webhook_url("https://discord.com/api/webhooks/1/SECRETHOOK-abc")

# Scenario 1: When 앱 모듈의 하위 로거가 비밀값을 남기면 Then 출력에는 가려진 값만 나온다
logging.getLogger("app.scheduler.naver_download").warning("요청 실패 https://x/y?token=SECRETTOKEN123 웹훅 %s", "https://discord.com/api/webhooks/1/SECRETHOOK-abc")
logging.getLogger("app.kakao_page_download.client").error("서명 주소 signature=SIGSECRET")
text = out.getvalue()
assert "SECRETTOKEN123" not in text and "SECRETHOOK-abc" not in text and "SIGSECRET" not in text, text
assert "token=***" in text and "signature=***" in text and "요청 실패" in text, text
print("1) 하위 로거 마스킹 OK")

# Scenario 2: When 설정을 한 번 더 적용해도(재시작 없이 다시 불림) Then 필터가 중복으로 쌓이지 않는다
m._configure_logging()
for h in logging.getLogger().handlers:
    assert sum(isinstance(f, m.RedactingFilter) for f in h.filters) == 1, h.filters
print("2) 중복 없음 OK")
print("ALL OK")
