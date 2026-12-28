"""웹툰 아카이빙 대상을 수정할 때 '기본 (전역)'(preset_id=None)을 고르면 이전 프리셋이 해제된다(#102)."""
import asyncio

import httpx

from app import db, repository
db.get_connection()
import app.main as m


async def main():
    preset = repository.create_filename_template_preset("규칙", "{title}")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        save = lambda **extra: c.post("/api/archive/targets", json={"title_id": "1", "dest_base_path": "보관", **extra})
        assert (await save(filename_template_preset_id=preset)).json()["filename_template_preset_id"] == preset
        # Scenario 1: 값을 보내지 않으면 그대로
        assert (await save()).json()["filename_template_preset_id"] == preset
        # Scenario 2: None을 보내면 기본(전역)으로 돌아간다
        r = await save(filename_template_preset_id=None)
        assert r.json()["filename_template_preset_id"] is None, r.json()
    print("ALL OK")


asyncio.run(main())
