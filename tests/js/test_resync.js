// 작가/태그 동기화 버튼(수동 실행 화면) — 누르면 동기화 요청을 보내고, 작가/태그 관리 화면은 열 때 목록을 새로 불러온다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  let kakaoAuthorCalls = 0;
  const routes = {
    "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/jobs/status": () => ({ registry: { status: "success", log: [] } }), "/api/registry/resync": { status: "started" },
    "/api/authors/interested": [], "/api/authors/candidates": [], "/api/tags/interested": [], "/api/watched-tags": [], "/api/tags/catalog": [],
    "/api/kakao/watched-authors": () => { kakaoAuthorCalls++; return []; }, "/api/kakao/authors/candidates": [],
  };
  const { w, run, calls } = makeApp(routes); await idle(); run("kakaoWebtoonsEnabled = true;");
  const $ = (id) => w.document.getElementById(id);
  ok($("page-manual-run").textContent.includes("카카오웹툰 관리를 켰으면 카카오페이지 작품도 함께 처리"), "안내 문구에 카카오 처리 설명이 있음");
  $("btn-resync-registry").click(); await idle();
  ok(calls.some((c) => c.url === "/api/registry/resync" && c.method === "POST"), "동기화 요청을 보냄");
  const before = kakaoAuthorCalls; run("window.__p = loadRegistryPage();"); await w.__p; await idle();
  ok(kakaoAuthorCalls > before, "작가/태그 관리 화면을 열면 카카오 작가 목록도 새로 불러옴");
  done();
})();
