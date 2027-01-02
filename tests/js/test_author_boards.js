// 작가 화면(네이버·카카오): 칩 구성, 눌렀을 때 부르는 API, 필터, 빈 안내 문구의 동작을 고정한다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const state = {
    naver: [
      { author_id: "1", author_name: "선택작가", enabled: true, is_origin: true },
      { author_id: "2", author_name: "", enabled: true, is_origin: false },
      { author_id: "3", author_name: "꺼둔작가", enabled: false, is_origin: true },
    ],
    kakao: [
      { author_id: "카선택", author_name: "카선택", enabled: true, is_origin: false },
      { author_id: "카 꺼둠", author_name: "카 꺼둠", enabled: false, is_origin: false },
    ],
  };
  const routes = {
    "/api/authors/interested": () => state.naver,
    "/api/authors/candidates": ["후보", "선택작가", "꺼둔작가"],
    "/api/authors/search": [{ author_id: "9", author_name: "후보" }],
    "/api/kakao/watched-authors": (opts) => (opts.method === "POST" ? {} : state.kakao),
    "/api/kakao/origin-authors": ["카후보"],
    "/api/kakao/authors/candidates": ["카후보", "카선택"],
  };
  const { w, run, calls } = makeApp(routes);
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const text = (c) => c.querySelector("span").textContent;
  const chips = (id) => Array.from($(id).querySelectorAll(".chip")).map(text);
  const load = async (fn) => { run(`window.__p = ${fn}();`); await w.__p; await idle(); };
  const click = async (id, label) => {
    calls.length = 0;
    Array.from($(id).querySelectorAll(".chip")).find((c) => text(c) === label).click();
    await idle();
    return calls.filter((c) => c.method === "POST").map((c) => [c.url, c.body ? JSON.parse(c.body) : null]);
  };
  const same = (a, b, msg) => ok(JSON.stringify(a) === JSON.stringify(b), `${msg}: ${JSON.stringify(a)}`);

  await load("loadAuthorList");
  same(chips("author-registered-chips"), ["선택작가 (원작)", "2"], "네이버 선택됨");
  same(chips("author-all-chips"), ["꺼둔작가 (원작)", "후보"], "네이버 사용 가능");
  same(await click("author-registered-chips", "선택작가 (원작)"), [["/api/watched-authors/1/disable", { author_name: "선택작가" }]], "네이버 해제");
  same(await click("author-all-chips", "꺼둔작가 (원작)"), [["/api/watched-authors/3/enable", { author_name: "꺼둔작가" }]], "네이버 다시 선택");
  same(await click("author-all-chips", "후보"), [["/api/watched-authors", { author_id: "9", author_name: "후보" }]], "네이버 후보 등록(검색 뒤)");

  await load("loadKakaoAuthorList");
  same(chips("kakao-author-registered-chips"), ["카선택"], "카카오 선택됨");
  same(chips("kakao-author-all-chips"), ["카 꺼둠", "카후보 (원작)"], "카카오 사용 가능");
  same(await click("kakao-author-registered-chips", "카선택"), [[`/api/kakao/watched-authors/${encodeURIComponent("카선택")}/disable`, null]], "카카오 해제");
  same(await click("kakao-author-all-chips", "카 꺼둠"), [[`/api/kakao/watched-authors/${encodeURIComponent("카 꺼둠")}/enable`, null]], "카카오 다시 선택");
  same(await click("kakao-author-all-chips", "카후보 (원작)"), [["/api/kakao/watched-authors", { author_name: "카후보" }]], "카카오 후보 등록");

  // 필터: 이름으로 좁힌다
  for (const [input, fn, box, query, want] of [["author-candidate-filter", "renderAllAuthors", "author-all-chips", "꺼둔", ["꺼둔작가 (원작)"]],
    ["kakao-author-candidate-filter", "renderKakaoAllAuthors", "kakao-author-all-chips", "후보", ["카후보 (원작)"]]]) {
    $(input).value = query; run(`${fn}();`); same(chips(box), want, `${box} 필터`);
    $(input).value = "없는이름"; run(`${fn}();`); ok($(box).textContent === "표시할 후보가 없습니다.", `${box} 후보 없음`);
    $(input).value = "";
  }

  state.naver = []; state.kakao = [];
  await load("loadAuthorList"); await load("loadKakaoAuthorList");
  ok($("author-registered-chips").textContent.startsWith("선택된 작가가 없습니다."), "네이버 빈 안내");
  ok($("kakao-author-registered-chips").textContent.startsWith("등록된 카카오웹툰 작가가 없습니다."), "카카오 빈 안내");

  // 선택 목록 조회 실패: "선택됨" 칸에만 오류를 보인다
  state.naver = [{ author_id: "1", author_name: "선택작가", enabled: true, is_origin: false }];
  const fail = (path) => { const real = w.fetch; w.fetch = async (url, opts) => String(url) === path ? { ok: false, status: 502, json: async () => ({ detail: "조회 실패" }), text: async () => "" } : real(url, opts); return () => { w.fetch = real; }; };
  const before = $("kakao-author-all-chips").innerHTML;
  let restore = fail("/api/kakao/watched-authors");
  await load("loadKakaoAuthorList"); restore();
  ok($("kakao-author-registered-chips").querySelector(".error") !== null && $("kakao-author-all-chips").innerHTML === before, "카카오 선택 목록 실패: 선택됨 칸에만 오류");

  // 후보 조회만 실패: "선택됨" 칩은 그대로, "사용 가능" 칸에 오류
  const fresh = makeApp(routes); await idle();
  const real = fresh.w.fetch;
  fresh.w.fetch = async (url, opts) => String(url) === "/api/authors/candidates" ? { ok: false, status: 502, json: async () => ({ detail: "후보 실패" }), text: async () => "" } : real(url, opts);
  fresh.run("window.__p = loadAuthorList();"); await fresh.w.__p; await idle();
  const box = (id) => fresh.w.document.getElementById(id);
  ok(box("author-registered-chips").querySelectorAll(".chip").length === 1 && box("author-all-chips").querySelector(".error") !== null, "네이버 후보만 실패: 선택됨 유지, 사용 가능 칸에 오류");
  done();
})();
