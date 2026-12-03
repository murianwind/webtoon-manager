"""실행 이력(job_history)과 회차 다운로드 이력(episode_history).
"""

import json
from datetime import datetime, timedelta, timezone

from app.db import fetchall, read_lock, write_transaction

from app.repository.common import (
    _now,
)

# ── job_history (스케줄 실행 이력) ───────────────────────────────

_JOB_HISTORY_KEEP_PER_JOB = 30

# 실행 방식 구분 — 정기(스케줄)로 돈 실행, 사용자가 눌러서 한 수동 실행. 구분을 모르는 기록(옛 기록 등)은 빈 문자열.
JOB_TRIGGER_SCHEDULED = "scheduled"
JOB_TRIGGER_MANUAL = "manual"
JOB_TRIGGERS = (JOB_TRIGGER_SCHEDULED, JOB_TRIGGER_MANUAL)


def _check_trigger(trigger_type: str | None, allow_empty: bool) -> None:
    allowed = JOB_TRIGGERS + (("",) if allow_empty else ())
    if trigger_type is not None and trigger_type not in allowed:
        raise ValueError(f"알 수 없는 실행 방식입니다: {trigger_type!r} (가능: {', '.join(JOB_TRIGGERS)})")


def add_job_history(job_name: str, started_at: str, finished_at: str, status: str, log: list[str], trigger_type: str = "") -> None:
    _check_trigger(trigger_type, allow_empty=True)
    with write_transaction() as conn:
        conn.execute(
            "INSERT INTO job_history (job_name, started_at, finished_at, status, log, trigger_type) VALUES (?, ?, ?, ?, ?, ?)",
            (job_name, started_at, finished_at, status, json.dumps(log), trigger_type),
        )
        # 작업마다(정기/수동은 따로) 최근 N개만 남기고 오래된 이력은 정리한다 — 수동을 여러 번 눌러도 정기 기록이 밀려나지 않게.
        conn.execute(
            """
            DELETE FROM job_history
            WHERE job_name = ? AND trigger_type = ? AND id NOT IN (
                SELECT id FROM job_history WHERE job_name = ? AND trigger_type = ? ORDER BY started_at DESC LIMIT ?
            )
            """,
            (job_name, trigger_type, job_name, trigger_type, _JOB_HISTORY_KEEP_PER_JOB),
        )


def list_job_history(limit_per_job: int = 10, trigger_type: str | None = None) -> list[dict]:
    """실행 이력 — 작업(이름+정기/수동)마다 최근 limit_per_job건씩, 시작 시각 최신순. trigger_type을 주면 그 방식의 기록만."""
    _check_trigger(trigger_type, allow_empty=False)
    with read_lock() as conn:
        where, params = ("WHERE trigger_type = ?", (trigger_type,)) if trigger_type else ("", ())
        groups = conn.execute(f"SELECT DISTINCT job_name, trigger_type FROM job_history {where}", params).fetchall()
        results: list[dict] = []
        for group in groups:
            rows = conn.execute(
                "SELECT * FROM job_history WHERE job_name = ? AND trigger_type = ? ORDER BY started_at DESC LIMIT ?",
                (group["job_name"], group["trigger_type"], limit_per_job),
            ).fetchall()
            for r in rows:
                results.append(
                    {
                        "id": r["id"],
                        "job_name": r["job_name"],
                        "trigger_type": r["trigger_type"],
                        "started_at": r["started_at"],
                        "finished_at": r["finished_at"],
                        "status": r["status"],
                        "log": json.loads(r["log"] or "[]"),
                    }
                )
    results.sort(key=lambda r: r["started_at"], reverse=True)
    return results


def delete_job_history_entry(entry_id: int) -> None:
    with write_transaction() as conn:
        conn.execute("DELETE FROM job_history WHERE id = ?", (entry_id,))


def clear_job_history() -> None:
    with write_transaction() as conn:
        conn.execute("DELETE FROM job_history")


def delete_job_history_older_than(days: int) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with write_transaction() as conn:
        cursor = conn.execute("DELETE FROM job_history WHERE started_at < ?", (cutoff,))
        return cursor.rowcount


# ── episode_history (회차 단위 다운로드 이력) ──────────────────────

def add_episode_history(
    title_id: str, title_name: str, episode_no: int, subtitle: str, status: str, error_msg: str = "",
    platform: str = "naver",
) -> None:
    with write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO episode_history
                (title_id, title_name, episode_no, subtitle, status, error_msg, downloaded_at, platform)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title_id, title_name, episode_no, subtitle, status, error_msg, _now(), platform),
        )


def list_episode_history(
    status: str | None = None, search: str = "", page: int = 1, page_size: int = 30
) -> tuple[list[dict], int]:
    """(행 목록, 전체 개수)를 반환한다 — 상태/제목 검색 필터 + 페이지네이션."""
    where_clauses = []
    params: list = []
    if status:
        where_clauses.append("status = ?")
        params.append(status)
    if search:
        where_clauses.append("(title_name LIKE ? OR subtitle LIKE ?)")
        pattern = f"%{search}%"
        params.extend([pattern, pattern])
    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    with read_lock() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM episode_history {where_sql}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM episode_history {where_sql} ORDER BY downloaded_at DESC LIMIT ? OFFSET ?",
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()

    result = [
        {
            "id": r["id"],
            "title_id": r["title_id"],
            "title_name": r["title_name"],
            "episode_no": r["episode_no"],
            "subtitle": r["subtitle"],
            "status": r["status"],
            "error_msg": r["error_msg"],
            "downloaded_at": r["downloaded_at"],
            "platform": r["platform"],
        }
        for r in rows
    ]
    return result, total


def delete_episode_history(entry_id: int) -> None:
    with write_transaction() as conn:
        conn.execute("DELETE FROM episode_history WHERE id = ?", (entry_id,))


def clear_episode_history() -> None:
    """이력만 지운다 (다운로드된 파일은 그대로 유지됨)."""
    with write_transaction() as conn:
        conn.execute("DELETE FROM episode_history")


def list_episode_history_since(since_iso: str) -> list[dict]:
    """지정 시각 이후에 기록된 모든 회차 이력을 반환한다 (성공/실패 전부, 페이지네이션 없음) —
    리포트 발송용으로, 지난 발송 이후 구간을 통째로 훑을 때 쓴다."""
    rows = fetchall(
        "SELECT * FROM episode_history WHERE downloaded_at > ? ORDER BY downloaded_at ASC",
        (since_iso,),
    )
    return [
        {
            "id": r["id"],
            "title_id": r["title_id"],
            "title_name": r["title_name"],
            "episode_no": r["episode_no"],
            "subtitle": r["subtitle"],
            "status": r["status"],
            "error_msg": r["error_msg"],
            "downloaded_at": r["downloaded_at"],
            "platform": r["platform"],
        }
        for r in rows
    ]


def list_episode_history_window(since_iso: str, until_iso: str) -> list[dict]:
    """(since_iso, until_iso] 구간의 이력 — 리포트 한 통이 담는 범위(지난 발송 이후 ~ 이번 묶음의 끝, 끝 포함). 묶음이 확정된 뒤에 끝난
    다운로드는 다음 묶음으로 남는다."""
    rows = fetchall(
        "SELECT * FROM episode_history WHERE downloaded_at > ? AND downloaded_at <= ? ORDER BY downloaded_at ASC",
        (since_iso, until_iso),
    )
    return [
        {
            "id": r["id"], "title_id": r["title_id"], "title_name": r["title_name"], "episode_no": r["episode_no"], "subtitle": r["subtitle"],
            "status": r["status"], "error_msg": r["error_msg"], "downloaded_at": r["downloaded_at"], "platform": r["platform"],
        }
        for r in rows
    ]


def list_episode_history_between(start_iso: str, end_iso: str) -> list[dict]:
    """[start_iso, end_iso) 구간의 이력을 반환한다 — 리포트 테스트 발송에서 "오늘"
    또는 "어제" 하루치만 정확히 뽑아낼 때 쓴다."""
    rows = fetchall(
        "SELECT * FROM episode_history WHERE downloaded_at >= ? AND downloaded_at < ? ORDER BY downloaded_at ASC",
        (start_iso, end_iso),
    )
    return [
        {
            "id": r["id"],
            "title_id": r["title_id"],
            "title_name": r["title_name"],
            "episode_no": r["episode_no"],
            "subtitle": r["subtitle"],
            "status": r["status"],
            "error_msg": r["error_msg"],
            "downloaded_at": r["downloaded_at"],
            "platform": r["platform"],
        }
        for r in rows
    ]


def delete_episode_history_older_than(days: int) -> int:
    """다운로드된 지 N일 넘은 이력을 지운다 (파일은 그대로 유지됨). 지운 개수를 반환."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with write_transaction() as conn:
        cursor = conn.execute("DELETE FROM episode_history WHERE downloaded_at < ?", (cutoff,))
        return cursor.rowcount
