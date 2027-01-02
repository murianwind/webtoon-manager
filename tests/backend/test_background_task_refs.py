"""백그라운드 태스크는 끝날 때까지 참조를 보관한다(#104, #106) — 참조가 없으면 끝나기 전에 가비지 컬렉션될 수 있다.
https://docs.python.org/3/library/asyncio-task.html#asyncio.create_task"""
import ast
from pathlib import Path

# Scenario 1: create_task/ensure_future의 결과를 버리거나 그대로 반환하는 코드가 없다(app/core/background.py 한 곳만 만든다)
ROOT = Path(__file__).resolve().parents[2] / "app"
loose = []
for path in ROOT.rglob("*.py"):
    if path.name == "background.py":
        continue
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, (ast.Expr, ast.Return)) and isinstance(node.value, ast.Call):
            func = node.value.func
            if getattr(func, "attr", getattr(func, "id", "")) in ("create_task", "ensure_future"):
                loose.append(f"{path.relative_to(ROOT)}:{node.lineno}")
assert loose == [], loose
print("1) 버려지는 태스크 없음 OK")

# Scenario 2: 헬퍼는 실행 중에는 참조를 갖고 있다가 끝나면 놓는다
import asyncio
from app.core import background


async def main():
    gate = asyncio.Event()
    task = background.spawn(gate.wait())
    assert task in background.running()
    gate.set()
    await task
    await asyncio.sleep(0)
    assert task not in background.running()


asyncio.run(main())
print("2) 헬퍼 참조 보관 OK")
print("ALL OK")
