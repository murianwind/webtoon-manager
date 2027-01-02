"""자동 처리(신작 스캔, 다운로드)가 바꾼 것을 모아 플랫폼별 실행 이력으로 남긴다 — "작가/태그 동기화", "메타 동기화".

작업 본문을 collect()로 감싸면 안쪽 깊은 곳에서 note_*로 적은 것이 끝날 때 플랫폼마다 한 건씩 남는다(적은 것이 없으면 남기지 않는다).
감싸지 않은 곳(동기화 버튼처럼 자기 로그가 따로 있는 실행)에서는 note_*가 아무것도 하지 않는다.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from app.core import job_outcome, job_status

REGISTRY, METADATA = "registry", "metadata_sync"
PLATFORM_CODE = {"네이버": "naver", "카카오": "kakao"}


@dataclass
class _Changes:
    trigger: str
    lines: dict[tuple[str, str], list[str]] = field(default_factory=dict)  # (작업, 플랫폼) → 줄(중복 없이, 적은 순서대로)


_current: ContextVar[_Changes | None] = ContextVar("auto_history", default=None)


def trigger() -> str | None:
    """지금 도는 자동 처리의 정기/수동 구분. 감싼 실행이 아니면 None."""
    changes = _current.get()
    return changes.trigger if changes else None


@contextmanager
def collect(run_trigger: str) -> Iterator[None]:
    changes = _Changes(run_trigger)
    token = _current.set(changes)
    try:
        yield
    finally:  # 작업이 중간에 실패해도 이미 바꾼 것은 남긴다
        _current.reset(token)
        for (job, platform), lines in changes.lines.items():
            job_status.record_event(job, lines, trigger=changes.trigger, platform=platform, auto=True)


def _note(job: str, platform_label: str, line: str) -> None:
    changes = _current.get()
    if changes is None:
        return
    lines = changes.lines.setdefault((job, PLATFORM_CODE[platform_label]), [])
    line = f"{job_outcome.CONTENT_MARK}{line}"
    if line not in lines:
        lines.append(line)


def note_author(platform_label: str, title: str, author_name: str) -> None:
    _note(REGISTRY, platform_label, f"작가 새로 등록: {author_name} ({title})")


def note_tags(platform_label: str, title: str, before: list[str], after: list[str]) -> None:
    """예전 태그가 없던 작품(처음 받아 온 것)은 변화로 보지 않는다."""
    if not before:
        return
    added = [t for t in after if t not in before]
    removed = [t for t in before if t not in after]
    if added:
        _note(REGISTRY, platform_label, f"[{title}] 태그 추가: {', '.join(added)}")
    if removed:
        _note(REGISTRY, platform_label, f"[{title}] 태그 삭제: {', '.join(removed)}")


def note_metadata(platform_label: str, title: str) -> None:
    _note(METADATA, platform_label, f"[{title}] info.xml 갱신")
