"""실행 이력(job_history)과 회차 다운로드 이력(episode_history).
"""

import json
from datetime import datetime, timedelta, timezone

from app.core import job_outcome
from app.db import fetchall, read_lock, write_transaction

from app.repository.common import (
    _now,
)

# ── job_history (스케줄 실행 이력) ───────────────────────────────

_JOB_HISTORY_KEEP_PER_JOB = 30

# 실행 방식 구분 — 정기(스케줄)로 돈 실행, 사용자가 눌러서 한 수동 실행. 구분을 모르는 기록(옛 기록 등)은 빈 문자열.
JOB_TRIGGER_SCHEDULED = "scheduled"
JOB_TRIGGER_MANUAL = "manual"
JOB_TRIGGER_WAITFREE = "waitfree"  # 기다무 충전 시각 다운로드(실행 이력)
JOB_TRIGGERS = (JOB_TRIGGER_SCHEDULED, JOB_TRIGGER_MANUAL, JOB_TRIGGER_WAITFREE)


def _check_trigger(trigger_type: str | None, allow_empty: bool) -> None:
    allowed = JOB_TRIGGERS + (("",) if allow_empty else ())
    if trigger_type is not None and trigger_type not in allowed:
        raise ValueError(f"알 수 없는 실행 방식입니다: {trigger_type!r} (가능: {', '.join(JOB_TRIGGERS)})")


def add_job_history(job_name: str, started_at: str, finished_at: str, status: str, log: list[str], trigger_type: str = "", platform: str = "", auto: bool = False) -> None:
    _check_trigger(trigger_type, allow_empty=True)
    with write_transaction() as conn:
        conn.execute(
            "INSERT INTO job_history (job_name, started_at, finished_at, status, log, trigger_type, platform, auto) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (job_name, started_at, finished_at, status, json.dumps(log), trigger_type, platform, int(auto)),
        )
        # 작업마다(정기/수동, 플랫폼, 자동 처리는 따로) 최근 N개만 남기고 오래된 이력은 정리한다 — 수동을 여러 번 눌러도 정기 기록이 밀려나지 않게.
        conn.execute(
            """
            DELETE FROM job_history
            WHERE job_name = ? AND trigger_type = ? AND platform = ? AND auto = ? AND id NOT IN (
                SELECT id FROM job_history WHERE job_name = ? AND trigger_type = ? AND platform = ? AND auto = ? ORDER BY started_at DESC LIMIT ?
            )
            """,
            (job_name, trigger_type, platform, int(auto), job_name, trigger_type, platform, int(auto), _JOB_HISTORY_KEEP_PER_JOB),
        )


def list_job_history(
    limit_per_job: int = 10, trigger_type: str | None = None, job_name: str | None = None, status: str | None = None, search: str = "",
    result: str | None = None, platform: str | None = None,
) -> list[dict]:
    """실행 이력 — 작업(이름+정기/수동)마다 최근 limit_per_job건씩, 시작 시각 최신순.

    trigger_type/job_name/status를 주면 그 조건의 기록만, search를 주면 로그 문장에 그 말이 있는 기록만(대소문자 무시). 구분·작업 종류·결과·검색으로
    좁혀 볼 때는 limit_per_job 대신 저장해 둔 기록 전부에서 찾는다(최근 10건 밖의 기록을 못 찾는 일이 없게)."""
    _check_trigger(trigger_type, allow_empty=False)
    needle = search.strip().casefold()
    if trigger_type or job_name or status or needle or result or platform:
        limit_per_job = _JOB_HISTORY_KEEP_PER_JOB
    filters = [(column, value) for column, value in (("trigger_type", trigger_type), ("job_name", job_name), ("status", status)) if value]
    conditions = [f"{column} = ?" for column, _ in filters]  # 칼럼 이름은 위에서 고정한 것만
    params = [value for _, value in filters]
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with read_lock() as conn:
        groups = conn.execute(f"SELECT DISTINCT job_name, trigger_type, platform, auto FROM job_history {where}", params).fetchall()
        group_where = " AND ".join(["job_name = ?", "trigger_type = ?", "platform = ?", "auto = ?", *conditions])
        results: list[dict] = []
        for group in groups:
            rows = conn.execute(
                f"SELECT * FROM job_history WHERE {group_where} ORDER BY started_at DESC LIMIT ?",
                (group["job_name"], group["trigger_type"], group["platform"], group["auto"], *params, limit_per_job),
            ).fetchall()
            results.extend(_job_history_row(r) for r in rows)
    if needle:
        results = [r for r in results if _log_contains(r["log"], needle)]
    if result:
        results = [r for r in results if r["result"] == result]
    if platform:
        results = [r for r in results if r["platform"] == platform]
    results.sort(key=lambda r: r["started_at"], reverse=True)
    return results


def _job_history_row(r) -> dict:
    log = json.loads(r["log"] or "[]")
    result, highlights = job_outcome.classify(r["job_name"], log)
    return {
        "id": r["id"], "job_name": r["job_name"], "trigger_type": r["trigger_type"], "started_at": r["started_at"],
        "finished_at": r["finished_at"], "status": r["status"], "log": log, "result": result, "highlights": highlights,
        "platform": r["platform"] or _platform_from_log(r["job_name"], log),
        "auto": bool(r["auto"]),  # 신작 스캔/다운로드가 남긴 것(버튼 실행이 아님)
    }


def _platform_from_log(job_name: str, log: list[str]) -> str:
    """플랫폼 칸이 없던 기록 — 로그의 [네이버]/[카카오] 표시가 한쪽만 있으면 그 플랫폼으로 본다."""
    if job_name != "subscription":  # 예전 동기화 버튼 기록은 네이버 줄에 표시가 없어 섞인 것을 구분할 수 없다
        return ""
    found = {code for label, code in (("[네이버]", "naver"), ("[카카오]", "kakao")) if any(label in line for line in log)}
    return found.pop() if len(found) == 1 else ""


def _log_contains(log: list[str], needle: str) -> bool:
    """로그 문장에 needle(casefold된 말)이 있는지 — 줄 앞의 "시각 — "은 빼고 본다. 로그가 JSON(한글은 \\uXXXX)으로 저장돼 SQL LIKE로는 찾을 수 없다."""
    return any(needle in line.split(" — ", 1)[-1].casefold() for line in log)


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
    platform: str = "naver", trigger_type: str = "",
) -> None:
    """trigger_type: 정기 스케줄로 받았으면 JOB_TRIGGER_SCHEDULED, 사용자가 눌러서 받았으면(수동 다운로드/수동 실행) JOB_TRIGGER_MANUAL, 모르면 빈 문자열."""
    _check_trigger(trigger_type, allow_empty=True)
    with write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO episode_history
                (title_id, title_name, episode_no, subtitle, status, error_msg, downloaded_at, platform, trigger_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title_id, title_name, episode_no, subtitle, status, error_msg, _now(), platform, trigger_type),
        )


def latest_episode_history(title_id: str, episode_no: int, platform: str = "naver") -> dict | None:
    """한 작품 한 회차의 가장 최근 다운로드 이력 한 줄(없으면 None) — "직전과 같은 실패를 또 남기지 않기" 같은 판단에 쓴다."""
    rows = fetchall(
        "SELECT * FROM episode_history WHERE title_id = ? AND episode_no = ? AND platform = ? ORDER BY id DESC LIMIT 1",
        (title_id, episode_no, platform),
    )
    return _episode_history_row(rows[0]) if rows else None


def _episode_history_row(r) -> dict:
    return {
        "id": r["id"], "title_id": r["title_id"], "title_name": r["title_name"], "episode_no": r["episode_no"], "subtitle": r["subtitle"],
        "status": r["status"], "error_msg": r["error_msg"], "downloaded_at": r["downloaded_at"], "platform": r["platform"],
        "trigger_type": r["trigger_type"],
    }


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

    result = [_episode_history_row(r) for r in rows]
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
    return [_episode_history_row(r) for r in rows]


def list_episode_history_window(since_iso: str, until_iso: str) -> list[dict]:
    """(since_iso, until_iso] 구간의 이력 — 리포트 한 통이 담는 범위(지난 발송 이후 ~ 이번 묶음의 끝, 끝 포함). 묶음이 확정된 뒤에 끝난
    다운로드는 다음 묶음으로 남는다."""
    rows = fetchall(
        "SELECT * FROM episode_history WHERE downloaded_at > ? AND downloaded_at <= ? ORDER BY downloaded_at ASC",
        (since_iso, until_iso),
    )
    return [_episode_history_row(r) for r in rows]


def list_episode_history_between(start_iso: str, end_iso: str) -> list[dict]:
    """[start_iso, end_iso) 구간의 이력을 반환한다 — 리포트 테스트 발송에서 "오늘"
    또는 "어제" 하루치만 정확히 뽑아낼 때 쓴다."""
    rows = fetchall(
        "SELECT * FROM episode_history WHERE downloaded_at >= ? AND downloaded_at < ? ORDER BY downloaded_at ASC",
        (start_iso, end_iso),
    )
    return [_episode_history_row(r) for r in rows]


def delete_episode_history_older_than(days: int) -> int:
    """다운로드된 지 N일 넘은 이력을 지운다 (파일은 그대로 유지됨). 지운 개수를 반환."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with write_transaction() as conn:
        cursor = conn.execute("DELETE FROM episode_history WHERE downloaded_at < ?", (cutoff,))
        return cursor.rowcount
