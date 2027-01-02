"""실행 이력 한 건이 "처리한 내용이 있었는가" — 작업이 남긴 로그 문장으로 정한다.

따로 저장하지 않고 조회할 때 정하므로 이 기능이 생기기 전의 기록에도 같은 규칙이 적용된다(DB 구조는 그대로).
로그 문장을 바꾸면 여기도 같이 고쳐야 한다(tests/backend/test_job_outcome.py가 문장별 판단을 확인한다).
"""
import re

HAS_RESULT = "yes"
NO_RESULT = "none"
UNKNOWN = ""  # 로그만으로 알 수 없음(예: 확인하기 전에 오류로 끝남) — "전체"에서만 보인다

CONTENT_MARK = "▸ "  # 무엇을 보냈는지/찾았는지 적은 줄의 머리표
_ALWAYS = frozenset({"subscription", "viewer_server"})  # 일이 있었을 때만 이력이 남는 작업
_SKIPPED = r"이번 정기 실행은 건너뜁니다"
_DOWNLOADED = r"화 (\"[^\"]*\" )?(완료|다운로드 실패|압축 실패)|번 회차 (받음|받기 실패|완료|다시 받아 교체)"

# 작업 → (처리한 것이 있었다는 줄, 처리한 것이 없었다는 줄). 있음 줄이 하나라도 있으면 있음, 아니면서 없음 줄이 있으면 없음.
_RULES: dict[str, tuple[str, str]] = {
    "download": (_DOWNLOADED + r"|처리 중 오류", r"다운로드 스캔 종료|받음 0회차"),
    "manual": (_DOWNLOADED + r"|처리 중 오류|받음 [1-9]\d*개|실패 [1-9]\d*개", r"수동 다운로드 종료|받음 0개"),
    "discovery": (r"신작 자동 추가|제외됨에서 구독|\([1-9]\d*건 추가\)|새 에피소드 [1-9]\d*건 알림|신작 [1-9]\d*건 자동 추가|완결 확인 알림 [1-9]\d*건|매일\+ 작품 [1-9]\d*개",
                  r"신작 0건 자동 추가|\(0건 추가\)|완결 확인 알림 0건|새 에피소드 0건 알림"),
    "quick_scan": (r"알아냄 [1-9]|판매 중지 [1-9]\d*개, 확인 실패", r"빠른 상태 스캔 완료|확인할 작품이 없습니다"),
    "report": (r"발송 완료", r"발송할 내용 없음|알릴 .*없습니다"),
    "kakao_event": (r"(발송 완료|실어 보냈습니다) \(\d+건\)", r"새 이벤트가 없습니다"),
    "kakao_gift": (r"선물 \d+장을 받았|받음 [1-9]\d*건", r"받을 선물이 없습니다|받음 0건"),
    "archive": (r"이동 완료:|이동 실패|[1-9]\d*개 파일 이동", r"0개 파일 이동"),
    "bulk_move": (r"이동 완료:|이동 실패|[1-9]\d*개 파일 이동", r"0개 파일 이동"),
    "registry": (r"[1-9]\d*개 (웹툰 )?처리 완료", r"0개 (웹툰 )?처리 완료"),
    "metadata_sync": (r"[1-9]\d*개 (웹툰|작품) 정리 완료", r"0개 (웹툰|작품) 정리 완료"),
}


def classify(job_name: str, log: list[str]) -> tuple[str, list[str]]:
    """(HAS_RESULT | NO_RESULT | UNKNOWN, 무엇을 처리했는지 보여 줄 로그 줄). 줄 앞의 "시각 — "은 빼고 본다."""
    if job_name in _ALWAYS:
        return HAS_RESULT, list(log) if job_name == "subscription" else []
    has_result, no_result = _RULES.get(job_name, (None, None))
    messages = [(line, line.split(" — ", 1)[-1]) for line in log]
    highlights = [line for line, message in messages if message.startswith(CONTENT_MARK) or (has_result and re.search(has_result, message))]
    if highlights:
        return HAS_RESULT, highlights
    empty = f"{no_result}|{_SKIPPED}" if no_result else _SKIPPED
    return (NO_RESULT if any(re.search(empty, message) for _, message in messages) else UNKNOWN), []
