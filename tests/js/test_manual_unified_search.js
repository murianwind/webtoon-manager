// 수동 다운로드: 플랫폼 선택 없이 네이버와 카카오페이지를 함께 검색하고, 카드에 플랫폼 표시만 붙는다
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const naverSearch = [{ title_id: "7", title: "네이버 일곱", thumbnail_url: "n7", subscription: null }, { title_id: "8", title: "네이버 여덟", thumbnail_url: "n8", subscription: "active" }];
  const kakaoSearch = [{ title_id: 9, title: "카카오 아홉", thumbnail_url: "k9", authors: "작가", status: "연재", subscription: null }];
  const byId = [
    { platform: "naver", title_id: "8", title: "네이버 여덟", thumbnail_url: "n8", authors: "글", status: "연재", subscription: "active" },
    { platform: "kakao", title_id: 8, title: "카카오 8번", thumbnail_url: "k8", authors: "가", status: "완결", subscription: null },
  ];
  const fail = { naver: false, kakao: false };
  const naverAnalysis = { title_id: "7", title: "네이버 일곱", thumbnail_url: "n7", subscription: null, episodes: [{ episode_no: 1, subtitle: "1화", owned: false, is_locked: false }] };
  const kakaoAnalysis = (id) => ({ series_id: id, title: `카카오 ${id}`, folder: "/dl/x", mode: "new_folder", existing_count: 0, marker: null, to_download_count: 1, locked_count: 0, downloaded_count: 0,
    before_start_count: 0, cookie_saved: true, logged_in: true, thumbnail_url: "t", authors: "a", subscription: null, tickets: null, site_total: 1, listed_count: 1, hidden_count: 0,
    excluded_video_count: 0, episodes: [{ number: 1, subtitle: "1화", state: "free", expire: null, free_at: null, downloaded: false, before_start: false, selectable: true }] });
  const routes = {
    "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/manual-download/search": () => { if (fail.naver) throw new Error("네이버 검색 실패"); return naverSearch; },
    "/api/kakao-manual/search": () => { if (fail.kakao) throw new Error("카카오 검색 실패"); return kakaoSearch; },
    "/api/manual-search/by-id": () => byId,
    "/api/manual-download/analyze": () => naverAnalysis,
    "/api/kakao-manual/analyze": (opts, url) => kakaoAnalysis(Number(new URL(url, "http://x").searchParams.get("series_id"))),
  };
  const { w, run, calls } = makeApp(routes); await idle(); run("kakaoWebtoonsEnabled = true;");
  const $ = (id) => w.document.getElementById(id);
  run(`switchToTab("manual-download");`); await idle();
  const go = async (q) => { calls.length = 0; $("manual-query").value = q; $("btn-manual-analyze").click(); await idle(); };
  const cards = () => [...w.document.querySelectorAll("#manual-search-results .webtoon-card")];
  const badge = (c) => (c.querySelector(".platform-badge") || {}).textContent;
  const urls = () => calls.map((c) => c.url.split("?")[0]);

  console.log("1) 플랫폼 선택이 없고 제목 검색은 양쪽을 함께 부른다");
  ok($("manual-platform") === null, "플랫폼 선택창이 없다");
  ok($("manual-query").placeholder.includes("제목") && $("manual-query").placeholder.includes("주소"), "안내 문구: " + $("manual-query").placeholder);
  await go("작품");
  ok(urls().includes("/api/manual-download/search") && urls().includes("/api/kakao-manual/search") && !urls().includes("/api/manual-search/by-id"), "양쪽 검색 API 호출(번호 조회는 아님): " + urls());
  ok(cards().length === 3 && JSON.stringify(cards().map(badge)) === '["네이버","네이버","카카오"]', "네이버 카드 → 카카오 카드 순서에 플랫폼 표시: " + cards().map(badge));
  ok(cards()[0].querySelector(".platform-badge").classList.contains("platform-naver") && cards()[2].querySelector(".platform-badge").classList.contains("platform-kakao"), "플랫폼 표시 모양은 전체목록 카드와 같은 클래스");
  ok(cards()[1].textContent.includes("구독 중") && cards()[2].textContent.includes("작가"), "구독 상태/카카오 작가 정보가 카드에 그대로 나온다");

  console.log("2) 카드의 '이 작품 분석'은 그 플랫폼 분석 화면만 보여 준다");
  const analyzeBtn = (c) => [...c.querySelectorAll("button")].find((b) => b.textContent === "이 작품 분석");
  analyzeBtn(cards()[2]).click(); await idle();
  ok(!$("kakao-manual-result").classList.contains("hidden") && $("manual-result").classList.contains("hidden") && $("manual-search-results").classList.contains("hidden"), "카카오 분석: 카카오 화면만 보이고 검색 결과는 숨는다");
  await go("작품"); analyzeBtn(cards()[0]).click(); await idle();
  ok($("kakao-manual-result").classList.contains("hidden") && !$("manual-result").classList.contains("hidden"), "네이버 분석: 카카오 화면은 숨고 네이버 화면이 보인다");

  console.log("3) 숫자를 입력하면 번호 작품이 맨 위에, 제목 검색 결과가 그 아래에 나온다");
  await go("8");
  ok(urls().includes("/api/manual-search/by-id") && calls.some((c) => c.url === "/api/manual-search/by-id?id=8"), "번호 조회 API도 부른다: " + calls.map((c) => c.url));
  ok(cards().length === 4 && JSON.stringify(cards().map(badge)) === '["네이버","카카오","네이버","카카오"]', "번호 작품 2개 + 제목 검색 중복 제외 나머지: " + cards().map((c) => badge(c) + ":" + c.querySelector(".webtoon-card-title").textContent));
  ok(cards()[0].querySelector(".webtoon-card-title").textContent === "네이버 여덟" && cards()[1].querySelector(".webtoon-card-title").textContent === "카카오 8번", "번호 작품이 맨 위");
  ok(cards().filter((c) => c.querySelector(".webtoon-card-title").textContent === "네이버 여덟").length === 1, "번호로 나온 작품이 제목 검색에도 있으면 한 번만 나온다");

  console.log("4) 주소를 입력하면 검색 없이 바로 분석한다");
  await go("https://page.kakao.com/content/77");
  ok(urls().length === 1 && calls[0].url === "/api/kakao-manual/analyze?series_id=77", "카카오 주소: " + calls.map((c) => c.url));
  ok(!$("kakao-manual-result").classList.contains("hidden") && $("manual-result").classList.contains("hidden"), "카카오 분석 화면");
  await go("https://comic.naver.com/webtoon/list?titleId=123456");
  ok(urls().length === 1 && calls[0].url === "/api/manual-download/analyze?title_id=123456", "네이버 주소: " + calls.map((c) => c.url));
  ok($("kakao-manual-result").classList.contains("hidden") && !$("manual-result").classList.contains("hidden"), "네이버 분석 화면");

  console.log("5) 한쪽 검색이 실패해도 나머지 결과는 보이고 실패는 한 줄로 알린다");
  fail.kakao = true; await go("작품");
  ok(cards().length === 2 && cards().every((c) => badge(c) === "네이버"), "네이버 카드는 그대로 나온다");
  ok($("manual-search-results").textContent.includes("카카오페이지 검색에 실패했습니다"), "실패 안내: " + $("manual-search-results").textContent.slice(-60));
  fail.kakao = false; fail.naver = true; await go("작품");
  ok(cards().length === 1 && badge(cards()[0]) === "카카오" && $("manual-search-results").textContent.includes("네이버 검색에 실패했습니다"), "네이버만 실패해도 같다");
  fail.kakao = true; await go("작품");
  ok(cards().length === 0 && $("manual-search-results").textContent.includes("네이버 검색에 실패했습니다") && $("manual-search-results").textContent.includes("카카오페이지 검색에 실패했습니다"), "둘 다 실패하면 둘 다 알린다");
  fail.kakao = false; fail.naver = false;

  console.log("6) 카카오 관리를 끄면 카카오는 부르지 않는다(숫자 조회 포함)");
  run("kakaoWebtoonsEnabled = false;");
  await go("작품");
  ok(urls().includes("/api/manual-download/search") && !urls().includes("/api/kakao-manual/search"), "카카오 검색 API를 부르지 않는다: " + urls());
  ok(cards().every((c) => badge(c) === "네이버"), "카드에 네이버만 나온다");
  await go("https://page.kakao.com/content/5");
  ok(urls().length === 0 || !urls().includes("/api/kakao-manual/analyze"), "카카오 주소도 분석하지 않는다");
  run("kakaoWebtoonsEnabled = true;");

  console.log("6-1) 느린 검색이 끝나기 전에 주소로 분석하면, 늦게 온 검색 결과가 분석 화면을 덮지 않는다");
  let release; const gate = new Promise((r) => { release = r; });
  routes["/api/manual-download/search"] = async () => { await gate; return naverSearch; };
  $("manual-query").value = "느린검색"; $("btn-manual-analyze").click();
  $("manual-query").value = "https://page.kakao.com/content/55"; $("btn-manual-analyze").click(); await new Promise((r) => setTimeout(r, 20));
  release(); await idle();
  ok(!$("kakao-manual-result").classList.contains("hidden") && $("manual-search-results").classList.contains("hidden"), "분석 화면이 유지되고 늦은 검색 결과는 그려지지 않는다");
  routes["/api/manual-download/search"] = naverSearch;

  console.log("6-2) 검색 결과에서 연 분석 화면에는 '검색 결과로 돌아가기'가 있고, 누르면 목록이 다시 보인다");
  const back = $("btn-manual-back-to-results");
  ok(back !== null && back.classList.contains("hidden"), "버튼이 있고 처음에는 숨김");
  await go("작품"); analyzeBtn(cards()[2]).click(); await idle();
  ok(!back.classList.contains("hidden") && $("manual-search-results").classList.contains("hidden") && !$("kakao-manual-result").classList.contains("hidden"), "카드에서 분석하면 버튼이 보인다(목록은 숨김)");
  $("btn-kakao-manual-reanalyze").click(); await idle();
  ok(!back.classList.contains("hidden"), "다시 분석해도 버튼이 유지된다");
  back.click();
  ok(back.classList.contains("hidden") && !$("manual-search-results").classList.contains("hidden") && $("kakao-manual-result").classList.contains("hidden") && $("manual-result").classList.contains("hidden") && cards().length === 3, "누르면 분석 화면이 닫히고 같은 검색 결과가 다시 보인다");
  analyzeBtn(cards()[0]).click(); await idle();
  ok(!back.classList.contains("hidden") && !$("manual-result").classList.contains("hidden"), "네이버 카드에서 분석해도 같다");
  await go("https://page.kakao.com/content/77");
  ok(back.classList.contains("hidden") && !$("kakao-manual-result").classList.contains("hidden"), "주소로 연 분석 화면에는 버튼이 없다(돌아갈 목록이 없음)");
  await go("작품"); analyzeBtn(cards()[2]).click(); await idle();
  run("openManualAnalysis('kakao', 88);"); await idle();
  ok(back.classList.contains("hidden"), "전체목록의 분석 버튼으로 연 화면에도 버튼이 없다");
  await go("작품"); analyzeBtn(cards()[2]).click(); await idle(); await go("작품");
  ok(back.classList.contains("hidden") && !$("manual-search-results").classList.contains("hidden"), "새로 검색하면 목록이 다시 보이므로 버튼은 숨는다");

  console.log("7) 결과가 없으면 안내 문구");
  routes["/api/manual-download/search"] = []; routes["/api/kakao-manual/search"] = [];
  await go("없는작품");
  ok($("manual-search-results").textContent.includes("일치하는 웹툰이 없습니다") && cards().length === 0, "일치하는 웹툰이 없습니다");
  done();
})();
