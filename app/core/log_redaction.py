"""
로그에 비밀이 남지 않게 마스킹한다.

- 디스코드 웹훅 URL / 봇 토큰: 설정에 저장된 값이 메시지에 그대로 들어 있으면 가린다.
- 카카오페이지 서명 주소: 이미지 주소의 token / signature / credential 쿼리 값(이 값만 알면 누구나 그 이미지를 받을 수 있다).
- 카카오페이지 로그인 쿠키: 저장된 쿠키 값이 메시지에 들어 있으면 가린다(예외 메시지에 요청 헤더가 섞이는 경우 대비).

비밀 목록을 읽다가 실패해도 로그 자체는 막지 않는다(로그가 사라지는 것보다 마스킹이 덜 되는 편이 낫다 — 그래도 주소 마스킹은 항상 한다).
"""

import logging
import re
import threading

from app.notify import discord_config
from app.sites.kakao import kakao_page_auth

_MASK = "***REDACTED***"
_MIN_SECRET_LENGTH = 10  # 이보다 짧은 값은 일반 문장과 겹쳐 오탐이 나기 쉬워서 값 비교로는 가리지 않는다
# 이름이 정확히 token/signature/credential인 쿼리 매개변수만(예: mytoken=은 제외 — 앞이 단어 경계여야 한다)
_QUERY_SECRET_RE = re.compile(r"(?i)\b(token|signature|credential)=([^&\s\"'<>;)]+)")


def _secret_values() -> list[str]:
    """지금 저장돼 있는 비밀 값들(디스코드 웹훅/봇 토큰, 카카오 로그인 쿠키 값). 매번 현재 값을 조회한다."""
    secrets = [discord_config.get_bot_token(), discord_config.get_webhook_url()]
    cookies = kakao_page_auth.load_cookies(quiet=True)
    if cookies:
        secrets.extend(kakao_page_auth.cookie_map(cookies).values())
    return [s for s in secrets if s and len(s) >= _MIN_SECRET_LENGTH]


_reading_secrets = threading.local()  # 비밀 목록을 읽는 도중 남긴 로그(쿠키 복호화 실패 경고 등)가 다시 비밀 목록을 읽어 재귀하지 않게


def redact(message: str) -> str:
    message = _QUERY_SECRET_RE.sub(lambda m: f"{m.group(1)}=***", message)
    if getattr(_reading_secrets, "active", False):
        return message  # 비밀 목록을 읽는 중에 남긴 로그 — 주소 마스킹만 한다
    _reading_secrets.active = True
    try:
        secrets = _secret_values()
    except Exception:
        return message  # 비밀 목록을 못 읽어도 로그는 계속 나간다
    finally:
        _reading_secrets.active = False
    for secret in secrets:
        if secret in message:
            message = message.replace(secret, _MASK)
    return message


def _redact_arg(value):
    return redact(value) if isinstance(value, str) else value


class RedactingFilter(logging.Filter):
    """로그 레코드의 최종 메시지(인자 반영 후)와 예외 traceback을 마스킹한다. 가릴 것이 없으면 레코드를 건드리지 않는다.
    가릴 것이 인자에만 있으면 인자 구조를 그대로 두고 문자열 인자만 가린다 — uvicorn 접속 로그처럼 포맷터가 record.args에서 값을 꺼내 쓰는 경우가 있어서, 인자를 비우면 포맷이 깨진다."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True  # 형식이 잘못된 로그 호출 — 호출한 코드로 예외를 올리지 않고 logging이 늘 하듯 핸들러가 "Logging error"로 처리하게 둔다
        redacted = redact(message)
        if redacted != message:
            record.msg, record.args = self._redacted_parts(record, redacted)
        if record.exc_info and not record.exc_text:
            # 포맷터는 exc_text가 있으면 그것을 쓴다 — 미리 만들어서 가려 둔다
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True

    @staticmethod
    def _redacted_parts(record: logging.LogRecord, redacted: str):
        """(msg, args) — 문자열 인자만 가려서 같은 결과가 나오면 인자 구조를 그대로 두고, 아니면(비밀이 msg 쪽에 있거나 인자에 걸쳐 있으면) 가린 최종 문장 하나로 바꾼다."""
        if isinstance(record.args, (tuple, dict)) and record.args:
            args = tuple(_redact_arg(a) for a in record.args) if isinstance(record.args, tuple) else {k: _redact_arg(v) for k, v in record.args.items()}
            try:
                if str(record.msg) % args == redacted:
                    return record.msg, args
            except (TypeError, ValueError, KeyError):
                pass
        return redacted, ()
