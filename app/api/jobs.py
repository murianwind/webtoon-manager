"""작업 실행/진행상황/이력: 지금 실행, 실행 상태, 실행 이력, 메타 동기화."""


import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import repository
from app.core import job_status, schedule_config
from app.download.kakao import engine as kakao_page_download
from app.catalog import quick_scan
from app.subscription import tracker
from app import scheduler as scheduler_mod
from app.scheduler import kakao_manual
from app.scheduler.split_job import JobBusy
from app.config import get_settings

from app.api.common import (
    RetentionDaysIn,
    RetentionDaysOut,
    start_background_once,
)


log = logging.getLogger(__name__)

router = APIRouter()



@router.post("/metadata/sync")
async def sync_metadata():
    """추적 중인 웹툰 폴더를 스캔해서 info.xml/cover.jpg 누락분만 다시 만든다. 이미 돌고 있으면 409(같은 파일을 동시에 고치지 않게)."""
    async def _run():
        settings = get_settings()
        job_status.mark_platform("metadata_sync", "naver")
        job_status.log_line("metadata_sync", "메타 동기화 시작")
        try:
            count = await tracker.sync_metadata_for_all(settings)
            job_status.log_line("metadata_sync", f"{count}개 웹툰 정리 완료")
            if await asyncio.to_thread(repository.get_setting, "kakao_webtoons_enabled") == "1":
                job_status.mark_platform("metadata_sync", "kakao")
                job_status.log_line("metadata_sync", "카카오 메타 동기화 시작")
                async with kakao_page_download.new_session() as kakao_session:
                    kakao_client = kakao_page_download.client_or_anonymous(kakao_session, settings.request_timeout_seconds)
                    kakao_count = await tracker.sync_kakao_metadata(kakao_client, settings)
                    kakao_page_download.persist_refreshed_cookies(kakao_client)
                job_status.log_line("metadata_sync", f"카카오 {kakao_count}개 작품 정리 완료")
            job_status.finish("metadata_sync", success=True)
        except Exception as e:
            job_status.log_line("metadata_sync", f"오류: {e}")
            job_status.finish("metadata_sync", success=False)

    return start_background_once("metadata_sync", "이미 메타 동기화가 진행 중입니다.", _run)


@router.post("/jobs/report/run")
async def run_report_job_now():
    """수동 버튼으로 누른 실행은 실제 테스트 목적이므로, 지난 발송 이후 기록이
    없어도 최근 기록으로라도 발송해서 실제로 잘 오는지 확인할 수 있게 한다."""
    try:
        await scheduler_mod.start_report_manual()
    except JobBusy as busy:
        raise HTTPException(status_code=409, detail=str(busy)) from busy
    return {"status": "started"}


@router.get("/jobs/status")
async def jobs_status():
    return await asyncio.to_thread(job_status.snapshot)


@router.get("/jobs/history")
async def jobs_history(
    limit_per_job: int = 10, trigger_type: Literal["scheduled", "manual", "waitfree"] | None = None,
    job_name: str | None = None, status: Literal["success", "error"] | None = None, search: str = "",
    result: Literal["yes", "none"] | None = None, platform: Literal["naver", "kakao"] | None = None,
):
    """통합 이력 — 정기(스케줄)·기다무 충전 시각으로 돈 실행과 수동 실행이 실제로 돌았는지/성공했는지 나중에 확인할 수 있다. trigger_type으로 정기/기다무/수동,
    job_name으로 작업 종류, status로 결과를 거르고 search로 로그 내용을 찾고, result로 처리한 내용이 있었던 실행(yes)/없었던 실행(none)을, platform으로 네이버/카카오 기록만 거른다."""
    return await asyncio.to_thread(repository.list_job_history, limit_per_job, trigger_type, job_name, status, search, result, platform)


@router.delete("/jobs/history/{entry_id}")
async def delete_job_history_entry(entry_id: int):
    await asyncio.to_thread(repository.delete_job_history_entry, entry_id)
    return {"status": "deleted"}


@router.delete("/jobs/history")
async def clear_all_job_history():
    await asyncio.to_thread(repository.clear_job_history)
    return {"status": "cleared"}


_KEY_JOB_HISTORY_RETENTION_DAYS = "job_history_retention_days"


@router.get("/jobs/history/retention-days", response_model=RetentionDaysOut)
async def get_job_history_retention_days():
    value = await asyncio.to_thread(repository.get_setting, _KEY_JOB_HISTORY_RETENTION_DAYS)
    return RetentionDaysOut(retention_days=int(value) if value else 0)


@router.post("/jobs/history/retention-days", response_model=RetentionDaysOut)
async def set_job_history_retention_days(payload: RetentionDaysIn):
    await asyncio.to_thread(
        repository.set_setting, _KEY_JOB_HISTORY_RETENTION_DAYS, str(payload.retention_days) if payload.retention_days > 0 else None
    )
    return await get_job_history_retention_days()


class QuickScanIn(BaseModel):
    scope: list[str] | None = None  # 확인할 그룹(etc=요일을 모르는 작품, mon~sun) — 없으면 전부(기타 먼저, 오늘부터 요일별로)


@router.post("/jobs/quick-scan/run")
async def trigger_quick_scan(payload: QuickScanIn | None = None):
    """빠른 상태 스캔(완결/휴재/요일만 가볍게) — 수동 실행 버튼과 전체목록 새로고침이 부른다(새로고침은 오늘/선택한 요일/기타만 범위로)."""
    scope = None
    if payload is not None and payload.scope is not None:
        invalid = [group for group in payload.scope if group not in ("etc", *quick_scan.WEEK)]
        if invalid:
            raise HTTPException(status_code=400, detail=f"알 수 없는 범위: {invalid}")
        scope = set(payload.scope)
    try:
        await scheduler_mod.start_quick_scan_manual(scope)
    except JobBusy as busy:
        raise HTTPException(status_code=409, detail=str(busy)) from busy
    return {"status": "started"}


@router.post("/jobs/kakao-gift/run")
async def trigger_kakao_gift_claim():
    try:
        await kakao_manual.start_gift_claim()
    except JobBusy as busy:
        raise HTTPException(status_code=409, detail=str(busy)) from busy
    return {"status": "started"}


@router.post("/jobs/kakao-event/run")
async def trigger_kakao_event_alert():
    try:
        await kakao_manual.start_event_alert()
    except JobBusy as busy:
        raise HTTPException(status_code=409, detail=str(busy)) from busy
    return {"status": "started"}


@router.post("/jobs/discovery/run")
async def trigger_discovery_job():
    try:
        await scheduler_mod.start_discovery_manual()
    except JobBusy as busy:
        raise HTTPException(status_code=409, detail=str(busy)) from busy
    return {"status": "started"}


def _default_manual_download_target() -> str:
    """"지금 실행"을 대상 없이 부르면, 등록된(꺼지지 않은) 다운로드 스케줄들이 받는 플랫폼 전체를 받는다. 스케줄이
    없으면 네이버만(예전 동작)."""
    platforms: set[str] = set()
    for entry in schedule_config.get_download_schedules(scheduler_mod.DEFAULT_SCHEDULES["download_job"]):
        if entry.mode != "off":
            platforms |= {"naver", "kakao"} if entry.target == "both" else {entry.target}
    if platforms == {"kakao"}:
        return "kakao"
    return "both" if platforms == {"naver", "kakao"} else "naver"


@router.post("/jobs/download/run")
async def trigger_download_job(target: str | None = None):
    if target is None:
        target = await asyncio.to_thread(_default_manual_download_target)
    if target not in schedule_config.VALID_TARGETS:
        raise HTTPException(status_code=400, detail=f"대상은 {schedule_config.VALID_TARGETS} 중 하나여야 합니다.")
    try:
        await scheduler_mod.start_download_manual(target)
    except JobBusy as busy:
        raise HTTPException(status_code=409, detail=str(busy)) from busy
    return {"status": "started", "target": target}
