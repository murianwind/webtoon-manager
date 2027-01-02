"""정기 실행과 수동 실행이 상태 칸·통합 이력은 따로 쓰고 잠금은 같이 쓰는 작업의 공통 규칙(빠른 상태 스캔, 신작 스캔 …).

- 정기 실행(run_scheduled): 상태 칸 "<작업>" — 수동 실행이 돌고 있으면 건너뛰고 그 사실을 [정기] 이력에 남긴다.
- 수동 실행(start_manual): 상태 칸 "<작업>_manual" — 이미 돌고 있으면 시작하지 않고 JobBusy를 낸다(API는 409로 바꾼다).
- 작업의 본문은 body(slot)로 넘긴다 — 본문은 자기가 로그를 남길 상태 칸 이름(slot)만 알면 된다. 칸의 시작(start)은 여기서 하고, 끝(finish)은 본문이 한다. 본문이 끝내지 못하고 예외를 내면 여기서 실패로 끝낸다(칸이 "실행 중"에 멈추지 않게).
"""
import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.core import background, job_status

log = logging.getLogger(__name__)


async def run_guarded(label: str, slot: str, body: Callable[[str], Awaitable[None]]) -> None:
    """본문을 돌리고, 본문이 스스로 끝내지 못한 예외(설정 읽기 실패 등)는 칸을 실패로 마무리해 이력에 남긴다(칸이 "실행 중"에 멈추지 않게)."""
    try:
        await body(slot)
    except Exception as e:
        log.exception("%s 중 예외 (%s)", label, slot)
        if job_status.snapshot()[slot]["status"] == "running":
            job_status.log_line(slot, f"오류: {e}")
            job_status.finish(slot, success=False)


class JobBusy(Exception):
    """이미 돌고 있어 수동 실행을 시작하지 않았다. scheduled: 돌고 있는 것이 정기 실행이면 True."""

    def __init__(self, label: str, scheduled: bool):
        super().__init__(f"정기 {label} 실행이 진행 중이라 시작하지 않았습니다. 끝난 뒤 다시 눌러 주세요." if scheduled else f"이미 {label} 실행이 진행 중입니다.")
        self.scheduled = scheduled


class SplitJob:
    def __init__(self, name: str, label: str):
        self.name = name  # 정기 상태 칸이자 통합 이력의 작업 이름
        self.label = label  # 사용자에게 보이는 작업 이름(안내 문구용)
        self.manual_slot = name + job_status.MANUAL_SUFFIX
        self.lock = asyncio.Lock()  # 정기와 수동이 함께 쓴다 — 둘이 동시에 돌면 같은 작품을 두 번 처리한다

    async def _guarded(self, slot: str, body: Callable[[str], Awaitable[None]]) -> None:
        await run_guarded(self.label, slot, body)

    async def start_manual(self, body: Callable[[str], Awaitable[None]]) -> asyncio.Task:
        """수동 실행을 시작한다 — 잠금을 잡고 백그라운드에서 body를 돌린 뒤 어떻게 끝나든 푼다."""
        if self.lock.locked():
            raise JobBusy(self.label, scheduled=job_status.snapshot()[self.name]["status"] == "running")  # 잠금만 쓰는 다른 작업(카카오 이벤트 알림 등)을 "정기"라고 하지 않는다
        await self.lock.acquire()  # 위에서 비어 있음을 확인했고 그 사이에 양보하지 않으므로 바로 잡힌다
        job_status.start(self.manual_slot)

        async def _run() -> None:
            try:
                await self._guarded(self.manual_slot, body)
            finally:
                self.lock.release()  # 어떻게 끝나든 풀어야 다음 실행이 막히지 않는다

        return background.spawn(_run())

    async def run_scheduled(self, body: Callable[[str], Awaitable[None]]) -> None:
        """정기 실행 — 이미 돌고 있으면(수동 또는 이전 정기 실행) 건너뛰고 [정기] 이력에 남긴다."""
        if self.lock.locked():
            job_status.record_event(self.name, [f"이미 실행 중인 {self.label}(수동 실행 또는 이전 정기 실행)이 있어 이번 정기 실행은 건너뜁니다"])
            return
        async with self.lock:
            job_status.start(self.name)
            await self._guarded(self.name, body)
