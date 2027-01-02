"""앱이 켜질 때 건 로그 마스킹이 앱 모듈(logging.getLogger(__name__))의 로그에도 적용되는지.
파이썬 로거 필터는 그 로거에 직접 남긴 기록에만 걸리고 하위 로거에서 올라온 기록에는 걸리지 않는다 — 그래서 루트 로거가 아니라 출력 핸들러에 걸어야 한다.
"""
import io
import logging

from app import db
from app.notify import discord_config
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
logging.getLogger("app.download.kakao.engine.client").error("서명 주소 signature=SIGSECRET")
text = out.getvalue()
assert "SECRETTOKEN123" not in text and "SECRETHOOK-abc" not in text and "SIGSECRET" not in text, text
assert "token=***" in text and "signature=***" in text and "요청 실패" in text, text
print("1) 하위 로거 마스킹 OK")

# Scenario 2: When 설정을 한 번 더 적용해도(재시작 없이 다시 불림) Then 필터가 중복으로 쌓이지 않는다
m._configure_logging()
for h in logging.getLogger().handlers:
    assert sum(isinstance(f, m.RedactingFilter) for f in h.filters) == 1, h.filters
print("2) 중복 없음 OK")

# Scenario 3: uvicorn 접속 로그 — 포맷터가 record.args에서 값을 꺼내 쓰므로 필터가 args 구조를 지우면 안 된다(문자열 값만 가린다)
from uvicorn.logging import AccessFormatter
access_out = io.StringIO()
access_handler = logging.StreamHandler(access_out)
access_handler.setFormatter(AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False))
access_logger = logging.getLogger("uvicorn.access")
access_logger.handlers = [access_handler]; access_logger.propagate = False
m._configure_logging()
access_logger.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", "/api/x?token=ACCESSSECRET", "1.1", 200)
line = access_out.getvalue()
assert "ACCESSSECRET" not in line and "token=***" in line and "1.2.3.4:5" in line and "200" in line and "GET /api/x" in line, line
print("3) uvicorn 접속 로그 OK")

# Scenario 4: 예외 traceback 속 비밀값도 가린다
out.truncate(0); out.seek(0)
try:
    raise RuntimeError("요청 실패 https://x/y?signature=TRACESECRET")
except RuntimeError:
    logging.getLogger("app.worker").exception("작업 실패")
text = out.getvalue()
assert "TRACESECRET" not in text and "signature=***" in text and "Traceback" in text, text
print("4) traceback 마스킹 OK")

# Scenario 5: 비밀 목록을 읽다가 그 안에서 경고 로그를 남겨도(쿠키 복호화 실패 등) 필터가 자기 자신을 다시 부르지 않는다
from app.core import log_redaction as lr
calls = []
orig = lr._secret_values
def noisy_secrets():
    calls.append(1)
    logging.getLogger("app.sites.kakao.kakao_page_auth").warning("저장된 쿠키를 읽지 못함 token=INNERSECRET")
    return []
lr._secret_values = noisy_secrets
out.truncate(0); out.seek(0)
logging.getLogger("app.x").warning("한 줄")
lr._secret_values = orig
text = out.getvalue()
assert len(calls) == 1 and text.count("저장된 쿠키를 읽지 못함") == 1 and "INNERSECRET" not in text and "한 줄" in text, (calls, text)
print("5) 재귀 없음 OK")

# Scenario 6: Given 복호화할 수 없는 카카오 쿠키가 저장돼 있다(암호화 키가 바뀐 환경) When 로그를 여러 줄 남기면 Then 쿠키 경고가 줄마다 따라붙지 않는다
from app import repository
repository.set_setting("kakao_page_cookies", "복호화할 수 없는 값")
out.truncate(0); out.seek(0)
for i in range(3):
    logging.getLogger("app.y").warning("줄 %d", i)
text = out.getvalue()
assert text.count("줄 ") == 3 and "쿠키를 읽지 못했습니다" not in text, text
repository.set_setting("kakao_page_cookies", None)
print("6) 쿠키 경고 반복 없음 OK")

# Scenario 7: When 형식 인자가 맞지 않는 로그를 남기면 Then 호출한 코드로 예외가 올라오지 않는다(logging의 기본 처리에 맡긴다)
logging.raiseExceptions = False
logging.getLogger("app.z").info("%d건", "숫자아님")
logging.raiseExceptions = True
print("7) 잘못된 형식 호출에 예외 없음 OK")
print("ALL OK")
