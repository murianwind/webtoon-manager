"""
잡(discovery/download/manual/registry) 진행 상황을 메모리에 잠깐 보관한다 — 실시간
폴링(설정 페이지가 2초마다 조회)용이라 컨테이너 재시작하면 사라져도 무방하다.

실행이 끝나면(finish) 그 실행의 결과(성공/실패 + 로그 전체)를 repository의
job_history 테이블에도 남긴다 — 스케줄대로 자동 실행된 잡이 실제로 돌았는지,
성공했는지를 나중에(설정 페이지를 안 보고 있었어도) 확인할 수 있어야 하기 때문이다.
"""

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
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
    trigger: str = ""  # 이번 실행의 구분 — start에서 정한다
    platform_marks: list[tuple[str, int]] = field(default_factory=list)  # (플랫폼, 그 플랫폼 로그가 시작하는 줄) — mark_platform


# ── 정기/수동 구분 ──
# 정기 실행과 수동 실행이 같은 작업을 쓰면 실시간 상태 칸도 둘로 나눈다(수동 실행 화면에 정기 실행 결과가 섞이지 않게).
# 정기 칸은 작업 이름 그대로("archive"), 수동 칸은 이름 뒤에 "_manual"("archive_manual") — 실행 이력(통합 이력)에는 둘 다 같은 이름으로 남고 구분(trigger_type)만 다르다.
# 칸을 나누지 않은 작업(웹툰 서버 등)과 예전 기록은 구분 없음("")으로 남는다.
MANUAL_SUFFIX = "_manual"
TRIGGER_MANUAL = "manual"  # 실행 이력의 구분 값 — repository.JOB_TRIGGER_*와 같은 글자(순환 import 때문에 여기 따로 둔다)
TRIGGER_SCHEDULED = "scheduled"
TRIGGER_WAITFREE = "waitfree"  # 기다무 충전 시각에 맞춰 도는 다운로드
_SPLIT_JOBS = frozenset({"archive", "quick_scan", "discovery", "report", "download"})  # 정기 칸과 수동 칸이 따로 있는 작업(정기 칸 이름)
_MANUAL_ONLY_JOBS = frozenset({"manual", "registry", "metadata_sync", "bulk_move", "subscription", "kakao_gift", "kakao_event"})  # 사용자가 눌러서만 일어나는 일


def history_name(job_name: str) -> str:
    """실행 이력에 남길 작업 이름 — 수동 칸("archive_manual")도 정기 칸과 같은 이름("archive")으로 남긴다."""
    return job_name[: -len(MANUAL_SUFFIX)] if job_name.endswith(MANUAL_SUFFIX) and job_name[: -len(MANUAL_SUFFIX)] in _SPLIT_JOBS else job_name


def trigger_of(job_name: str) -> str:
    """이 상태 칸의 실행이 정기인지 수동인지(실행 이력의 구분). 모르면 빈 문자열."""
    if job_name in _MANUAL_ONLY_JOBS or history_name(job_name) != job_name:
        return TRIGGER_MANUAL
    if job_name in _SPLIT_JOBS:
        return TRIGGER_SCHEDULED
    return ""


def current_trigger(job_name: str) -> str:
    """지금(마지막으로) 이 칸에서 시작한 실행의 구분."""
    with _lock:
        return _statuses[job_name].trigger or trigger_of(job_name)


_statuses: dict[str, _JobStatus] = {
    "discovery": _JobStatus(),  # 정기(스케줄) 신작 스캔
    "discovery_manual": _JobStatus(),  # 수동 신작 스캔("지금 실행") — 수동 실행 화면이 보는 칸
    "download": _JobStatus(),  # 정기(스케줄)·기다무 충전 시각 다운로드
    "download_manual": _JobStatus(),  # 수동 다운로드("지금 실행") — 수동 실행 화면이 보는 칸
    "manual": _JobStatus(),
    "registry": _JobStatus(),
    "metadata_sync": _JobStatus(),
    "report": _JobStatus(),  # 정기 리포트 발송(1분 확인이 묶음을 확정해 보내는 발송, 단독 알림)
    "report_manual": _JobStatus(),  # 수동 리포트 발송(버튼 = 테스트 발송) — 수동 실행 화면이 보는 칸
    "quick_scan": _JobStatus(),  # 정기(매일 새벽) 빠른 상태 스캔
    "quick_scan_manual": _JobStatus(),  # 수동 빠른 상태 스캔(버튼·전체목록 새로고침) — 수동 실행 화면이 보는 칸
    "archive": _JobStatus(),  # 정기 아카이빙
    "archive_manual": _JobStatus(),  # 수동 아카이빙("지금 이동") — 수동 실행 화면이 보는 칸
    "bulk_move": _JobStatus(),
    "kakao_gift": _JobStatus(),  # 수동 실행 "카카오 선물 받기"(자동 받기는 실행 이력에만 남는다)
    "kakao_event": _JobStatus(),  # 수동 실행 "카카오 이벤트 알림"(자동 알림은 실행 이력에만 남는다)
    "viewer_server": _JobStatus(),  # 웹툰 서버(뷰어)와 주고받은 일 — 스캔 주기, 읽은 회차 조회, 바로가기 링크 조회
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def start(job_name: str, trigger: str | None = None) -> None:
    with _lock:
        st = _statuses[job_name]
        st.status = "running"
        st.started_at = _now()
        st.finished_at = None
        st.log = []
        st.trigger = trigger or trigger_of(job_name)
        st.platform_marks = []


def mark_platform(job_name: str, platform: str) -> None:
    """이 뒤의 로그는 platform("naver"/"kakao")의 것 — 끝날 때 플랫폼마다 한 건씩 이력을 남긴다(화면의 진행 로그는 하나 그대로)."""
    with _lock:
        _statuses[job_name].platform_marks.append((platform, len(_statuses[job_name].log)))


def log_line(job_name: str, line: str) -> None:
    with _lock:
        st = _statuses[job_name]
        st.log.append(f"{_now()} — {line}")
        start = st.platform_marks[-1][1] if st.platform_marks else 0  # 상한은 플랫폼마다 — 뒤 플랫폼의 로그가 길어도 앞의 것은 남는다
        if len(st.log) - start > _MAX_LOG_LINES:
            del st.log[start:len(st.log) - _MAX_LOG_LINES]


# 다운로드는 안쪽 깊은 곳(네이버/카카오 작품 처리)에서 로그를 남긴다 — 칸 이름을 일일이 넘기지 않고, 지금 도는 실행이 정해 둔 칸으로 가게 한다.
# ContextVar라서 동시에 도는 정기/수동 실행(서로 다른 태스크)이 각자의 칸을 쓴다.
_download_slot: ContextVar[str] = ContextVar("download_slot", default="download")


@contextmanager
def download_slot(slot: str) -> Iterator[None]:
    """이 안에서 log_download가 남기는 로그를 slot 칸으로 보낸다."""
    token = _download_slot.set(slot)
    try:
        yield
    finally:
        _download_slot.reset(token)


def download_slot_name() -> str:
    return _download_slot.get()


def log_download(line: str) -> None:
    """지금 도는 다운로드 실행의 칸(정기 "download" / 수동 "download_manual")에 로그를 남긴다."""
    log_line(_download_slot.get(), line)


def record_event(job_name: str, lines: list[str], success: bool = True, trigger: str | None = None, platform: str = "", auto: bool = False) -> None:
    """한 번에 끝나는 일(구독 한 건 등)을 실시간 상태(start/finish)를 거치지 않고 바로 실행 이력 한 건으로 남긴다 —
    같은 이름의 다른 실행이 진행 중이어도 그 로그를 건드리지 않는다."""
    from app import repository  # 순환 import 방지용 지연 import

    now = _now()
    try:
        repository.add_job_history(history_name(job_name), now, now, "success" if success else "error", [f"{now} — {line}" for line in lines], trigger or trigger_of(job_name), platform=platform, auto=auto)
    except Exception as e:
        log.warning("실행 이력 저장 실패 (%s): %s", job_name, e)


_finish_listeners: list = []


def add_finish_listener(listener) -> None:
    """작업이 끝날 때마다 listener(job_name)을 부른다(같은 것을 두 번 등록하지 않는다) — 다운로드 리포트가 "다운로드가 끝났다"를 알기 위해 쓴다."""
    if listener not in _finish_listeners:
        _finish_listeners.append(listener)


def _platform_parts(lines: list[str], marks: list[tuple[str, int]], status: str) -> list[tuple[str, list[str], str]]:
    """(플랫폼, 로그, 결과) 목록. 나눈 표시가 없으면 통째로 한 건. 실패는 멈춘 곳(마지막 플랫폼)에만 남긴다."""
    if not marks:
        return [("", lines, status)]
    starts = [0] + [index for _, index in marks[1:]]
    ends = starts[1:] + [len(lines)]
    return [(platform, lines[a:b], status if n == len(marks) - 1 else "success")
            for n, ((platform, _), a, b) in enumerate(zip(marks, starts, ends))]


def finish(job_name: str, success: bool) -> None:
    with _lock:
        st = _statuses[job_name]
        st.status = "success" if success else "error"
        st.finished_at = _now()
        started_at, finished_at, log_copy = st.started_at, st.finished_at, list(st.log)
        trigger = st.trigger or trigger_of(job_name)
        parts = _platform_parts(log_copy, st.platform_marks, st.status)

    # DB 쓰기는 락 밖에서 — repository의 write_transaction이 자체적으로 직렬화하므로
    # job_status의 락을 오래 붙잡을 필요가 없다.
    from app import repository  # 순환 import 방지용 지연 import

    try:
        for platform, lines, status in parts:
            repository.add_job_history(history_name(job_name), started_at or finished_at, finished_at, status, lines, trigger, platform=platform)
    except Exception as e:
        log.warning("실행 이력 저장 실패 (%s): %s", job_name, e)  # 이력 저장 실패가 잡 자체의 실행 결과에 영향을 주면 안 되지만, 흔적은 남긴다

    for listener in list(_finish_listeners):
        try:
            listener(job_name)
        except Exception as e:
            log.warning("작업 종료 리스너 실패 (%s): %s", job_name, e)  # 리스너 실패가 작업 결과에 영향을 주면 안 된다


def _restore_target(entry: dict) -> str | None:
    """실행 이력의 한 줄을 어느 상태 칸에 복원할지 — 정기/수동 칸이 나뉜 작업은 수동 칸에는 마지막 "수동" 기록만 넣는다(수동 화면에 정기 실행이나 구분 없는 옛 기록이 나오지 않게),
    정기 칸은 수동 화면이 보지 않으니 복원하지 않는다. 나뉘지 않은 작업은 이름 그대로 복원한다."""
    name = entry["job_name"]
    if entry.get("auto"):
        return None  # 신작 스캔/다운로드가 남긴 기록은 버튼 실행의 결과가 아니다
    if name not in _SPLIT_JOBS:
        if name in _MANUAL_ONLY_JOBS and entry.get("trigger_type") not in (TRIGGER_MANUAL, "", None):
            return None  # 자동 실행도 같은 이름으로 남는 작업(카카오 선물·이벤트) — 수동 실행 화면에는 버튼 실행만
        return name
    return name + MANUAL_SUFFIX if entry.get("trigger_type") == TRIGGER_MANUAL else None


def restore_last_runs() -> None:
    """앱이 시작될 때 메모리 상태가 비어 있는 작업(idle)에 실행 이력의 가장 최근 실행(결과와 로그)을 채운다 — 재시작해도 수동 실행 화면에 마지막 실행의 성공/실패와 로그가 남아 있게.
    다음 실행을 시작(start)하면 지워진다. 이미 실행 중이거나 이번 실행 기록이 있는 작업은 건드리지 않고, 작업 종료 알림(리스너)도 일으키지 않는다. 이력을 못 읽어도 시작을 막지 않는다."""
    from app import repository  # 순환 import 방지용 지연 import

    try:
        latest = repository.list_job_history(limit_per_job=1)
    except Exception as e:
        log.warning("마지막 실행 복원 실패(건너뜀): %s", e)
        return
    latest.sort(key=lambda entry: entry.get("platform") == "kakao")  # 플랫폼별로 나뉜 실행은 네이버 → 카카오 순서로 이어 붙인다
    latest.sort(key=lambda entry: entry["started_at"], reverse=True)  # 같은 칸에 후보가 둘 이상이면(정기/수동이 섞인 이력) 가장 최근 것이 먼저 오게
    with _lock:
        restored: set[str] = set()
        for entry in latest:
            target = _restore_target(entry)
            st = _statuses.get(target) if target else None
            if st is not None and target in restored and entry.get("platform") and entry["started_at"] == st.started_at:
                # 한 번의 실행이 플랫폼별 두 건으로 남은 것 — 로그를 합치고, 한쪽이라도 실패면 실패
                st.log = st.log + list(entry["log"])[-_MAX_LOG_LINES:]
                st.status = "error" if "error" in (st.status, entry["status"]) else st.status
                continue
            if st is None or target in restored or st.status != "idle" or entry["status"] not in ("success", "error"):
                continue
            st.status, st.started_at, st.finished_at, st.log = entry["status"], entry["started_at"], entry["finished_at"], list(entry["log"])[-_MAX_LOG_LINES:]
            restored.add(target)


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
