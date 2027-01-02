"""백그라운드 태스크 만들기 — 참조를 끝날 때까지 보관한다. 참조가 없으면 끝나기 전에 가비지 컬렉션될 수 있다(잠금·실행 상태가 남는다).
https://docs.python.org/3/library/asyncio-task.html#asyncio.create_task"""
import asyncio
from collections.abc import Coroutine

_tasks: set[asyncio.Task] = set()


def spawn(coro: Coroutine) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


def running() -> frozenset[asyncio.Task]:
    return frozenset(_tasks)
