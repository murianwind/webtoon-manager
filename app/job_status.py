"""
잡(discovery/download/manual/registry) 진행 상황을 메모리에 잠깐 보관한다 — 실시간
폴링(설정 페이지가 2초마다 조회)용이라 컨테이너 재시작하면 사라져도 무방하다.

실행이 끝나면(finish) 그 실행의 결과(성공/실패 + 로그 전체)를 repository의
job_history 테이블에도 남긴다 — 스케줄대로 자동 실행된 잡이 실제로 돌았는지,
성공했는지를 나중에(설정 페이지를 안 보고 있었어도) 확인할 수 있어야 하기 때문이다.
"""

import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

log = logging.getLogger(__name__)

_MAX_LOG_LINES = 300
_lock = threading.Lock()


@dataclass
class _JobStatus:
    status: str = "idle"  # idle | running | success | error
    started_at: str | None = None
    finished_at: str | None = None
    log: list[str] = field(default_factory=list)


_statuses: dict[str, _JobStatus] = {
    "discovery": _JobStatus(),
    "download": _JobStatus(),
    "manual": _JobStatus(),
    "registry": _JobStatus(),
    "metadata_sync": _JobStatus(),
    "report": _JobStatus(),
    "quick_scan": _JobStatus(),
    "archive": _JobStatus(),
    "bulk_move": _JobStatus(),
    "viewer_server": _JobStatus(),  # 웹툰 서버(뷰어)와 주고받은 일 — 스캔 주기, 읽은 회차 조회, 바로가기 링크 조회
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def start(job_name: str) -> None:
    with _lock:
        st = _statuses[job_name]
        st.status = "running"
        st.started_at = _now()
        st.finished_at = None
        st.log = []


def log_line(job_name: str, line: str) -> None:
    with _lock:
        st = _statuses[job_name]
        st.log.append(f"{_now()} — {line}")
        if len(st.log) > _MAX_LOG_LINES:
            st.log = st.log[-_MAX_LOG_LINES:]


def record_event(job_name: str, lines: list[str], success: bool = True) -> None:
    """한 번에 끝나는 일(구독 한 건 등)을 실시간 상태(start/finish)를 거치지 않고 바로 실행 이력 한 건으로 남긴다 —
    같은 이름의 다른 실행이 진행 중이어도 그 로그를 건드리지 않는다."""
    from app import repository  # 순환 import 방지용 지연 import

    now = _now()
    try:
        repository.add_job_history(job_name, now, now, "success" if success else "error", [f"{now} — {line}" for line in lines])
    except Exception as e:
        log.warning("실행 이력 저장 실패 (%s): %s", job_name, e)


_finish_listeners: list = []


def add_finish_listener(listener) -> None:
    """작업이 끝날 때마다 listener(job_name)을 부른다(같은 것을 두 번 등록하지 않는다) — 다운로드 리포트가 "다운로드가 끝났다"를 알기 위해 쓴다."""
    if listener not in _finish_listeners:
        _finish_listeners.append(listener)


def finish(job_name: str, success: bool) -> None:
    with _lock:
        st = _statuses[job_name]
        st.status = "success" if success else "error"
        st.finished_at = _now()
        started_at, finished_at, log_copy = st.started_at, st.finished_at, list(st.log)

    # DB 쓰기는 락 밖에서 — repository의 write_transaction이 자체적으로 직렬화하므로
    # job_status의 락을 오래 붙잡을 필요가 없다.
    from app import repository  # 순환 import 방지용 지연 import

    try:
        repository.add_job_history(job_name, started_at or finished_at, finished_at, st.status, log_copy)
    except Exception as e:
        log.warning("실행 이력 저장 실패 (%s): %s", job_name, e)  # 이력 저장 실패가 잡 자체의 실행 결과에 영향을 주면 안 되지만, 흔적은 남긴다

    for listener in list(_finish_listeners):
        try:
            listener(job_name)
        except Exception as e:
            log.warning("작업 종료 리스너 실패 (%s): %s", job_name, e)  # 리스너 실패가 작업 결과에 영향을 주면 안 된다


def restore_last_runs() -> None:
    """앱이 시작될 때 메모리 상태가 비어 있는 작업(idle)에 실행 이력의 가장 최근 실행(결과와 로그)을 채운다 — 재시작해도 수동 실행 화면에 마지막 실행의 성공/실패와 로그가 남아 있게.
    다음 실행을 시작(start)하면 지워진다. 이미 실행 중이거나 이번 실행 기록이 있는 작업은 건드리지 않고, 작업 종료 알림(리스너)도 일으키지 않는다. 이력을 못 읽어도 시작을 막지 않는다."""
    from app import repository  # 순환 import 방지용 지연 import

    try:
        latest = repository.list_job_history(limit_per_job=1)
    except Exception as e:
        log.warning("마지막 실행 복원 실패(건너뜀): %s", e)
        return
    with _lock:
        for entry in latest:
            st = _statuses.get(entry["job_name"])
            if st is None or st.status != "idle" or entry["status"] not in ("success", "error"):
                continue
            st.status, st.started_at, st.finished_at, st.log = entry["status"], entry["started_at"], entry["finished_at"], list(entry["log"])[-_MAX_LOG_LINES:]


def snapshot() -> dict:
    with _lock:
        return {
            name: {
                "status": st.status,
                "started_at": st.started_at,
                "finished_at": st.finished_at,
                "log": list(st.log),
            }
            for name, st in _statuses.items()
        }
