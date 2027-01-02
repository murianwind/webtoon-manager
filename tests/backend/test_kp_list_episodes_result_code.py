"""회차 목록이 HTTP 200에 오류 코드(result_code != 0)를 담아 오면 빈 목록·일부 목록이 아니라 None이다(#105)."""
import asyncio
import json
from http.cookies import SimpleCookie

from app import db
db.get_connection()
from app.download.kakao import engine as kp
from app.download.kakao.engine import client as kp_client


class R:
    def __init__(self, data):
        self.status, self._d, self.cookies = 200, data, SimpleCookie()
    async def json(self, content_type=None): return self._d
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False


def page(order, has_next):
    item = {"product_id": 7000 + order, "title": f"작품 {order}화", "is_free": True, "order_value": order, "page_count": 2, "hidden": False, "slide_type": "SD03", "service_property": {}}
    return {"result_code": 0, "result": {"series_item": {"id": 1, "title": "작품"}, "list": [{"cursor_index": order, "item": item}], "has_next": has_next}}


class Site:
    def __init__(self, *pages): self.pages, self.calls = list(pages), 0
    def get(self, url, **k):
        data = self.pages[self.calls]; self.calls += 1
        return R(json.loads(json.dumps(data)))


async def no_sleep(*a, **k): return None
kp_client.asyncio.sleep = no_sleep
listing = lambda *pages: asyncio.run(kp.KakaoPageClient(Site(*pages), {}, 10).list_episodes(1))
ERROR = {"result_code": -500, "message": "오류"}

assert listing(ERROR) is None, "첫 쪽 오류"
assert listing(page(1, True), ERROR) is None, "뒤쪽 오류"
assert [e.number for e in listing(page(1, True), page(2, False))[1]] == [1, 2]
print("ALL OK")
