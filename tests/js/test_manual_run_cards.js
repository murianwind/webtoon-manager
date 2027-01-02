// 수동 실행 화면 구성: 「조회/동기화」 카드와 「다운로드/리포트」 카드로 나뉘고, 작가/태그 동기화(작가/태그 관리에서 옮겨 옴)는 앞 카드에 있다.
// ?는 각 카드 버튼 줄의 맨 끝(다른 화면처럼 이름/버튼 뒤)에 있다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  let registry = { status: "idle", log: [] };
  const routes = { "/api/jobs/status": () => ({ registry }), "/api/registry/resync": { status: "started" } };
  const { w, run, calls } = makeApp(routes); await idle();
  const doc = w.document, $ = (id) => doc.getElementById(id);
  const page = $("page-manual-run");
  const cards = [...page.querySelectorAll(":scope > .settings-card")];
  const first = cards[0], second = cards[1];
  const rowIds = (card) => [...card.querySelector(".manual-run-buttons").children].map((e) => e.id || e.tagName.toLowerCase() + (e.classList.contains("help") ? ".help" : ""));
  const blockIds = (card) => [...card.querySelectorAll(".job-status-block h3 .badge")].map((b) => b.id);

  // Scenario 1: 카드는 네 개(조회/동기화, 다운로드/리포트, 카카오, 아카이빙 수동 실행)
  ok(cards.length === 4 && !!cards[3].querySelector("#archive-manual-select-list"), "카드 네 개, 넷째는 아카이빙 수동 실행: " + cards.length);

  // Scenario 2: 첫 카드 — 신작 스캔 · 빠른 상태 스캔 · 메타 동기화 · 작가/태그 동기화 + 맨 끝 ?
  ok(JSON.stringify(rowIds(first)) === JSON.stringify(["btn-run-discovery", "btn-run-quick-scan", "btn-run-metadata-sync", "btn-resync-registry", "span.help"]), "첫 카드 버튼 줄: " + rowIds(first));
  ok($("btn-resync-registry").textContent.trim() === "작가/태그 동기화", "버튼 이름이 '작가/태그 동기화': " + $("btn-resync-registry").textContent);
  ok(JSON.stringify(blockIds(first)) === JSON.stringify(["discovery-status-badge", "quick_scan-status-badge", "metadata_sync-status-badge", "registry-status-badge"]), "첫 카드 상태 블록: " + blockIds(first));
  ok(first.querySelector(".job-status-block:last-child h3").textContent.includes("작가/태그 동기화 상태") && first.contains($("registry-resync-status")), "작가/태그 동기화 상태 블록에 한 줄 상태 문구");
  ok(!first.querySelector("#registry-log") && !first.querySelector("#registry-resync-status").closest(".job-log"), "작가/태그 동기화는 로그 칸 없이 한 줄 문구만");

  // Scenario 3: 둘째 카드 — 대상 선택 · 다운로드 실행 · 리포트 발송 + 맨 끝 ?
  ok(JSON.stringify(rowIds(second)) === JSON.stringify(["run-download-target", "btn-run-download", "btn-run-report", "span.help"]), "둘째 카드 버튼 줄: " + rowIds(second));
  ok(JSON.stringify(blockIds(second)) === JSON.stringify(["download-status-badge", "report-status-badge"]), "둘째 카드 상태 블록: " + blockIds(second));

  // Scenario 4: ? 설명 — 첫 카드에 빠른 상태 스캔/메타 동기화/작가·태그 동기화, 둘째 카드에 다운로드/리포트
  const h1 = first.querySelector(".help-text"), h2 = second.querySelector(".help-text");
  ok(["신작 스캔 실행", "빠른 상태 스캔", "메타 동기화", "작가/태그 동기화"].every((k) => [...h1.querySelectorAll(".help-line b")].some((b) => b.textContent.trim() === k)), "첫 카드 ? 설명 항목: " + [...h1.querySelectorAll(".help-line b")].map((b) => b.textContent));
  ok(h1.textContent.includes("작가/태그 정보를 다시 채우고") && h1.textContent.includes("\"선택됨\"은 바꾸지 않습니다") && !h1.textContent.includes("전체 재동기화"), "작가/태그 동기화 설명(이름 변경 반영)");
  ok(["다운로드 실행", "리포트 발송"].every((k) => [...h2.querySelectorAll(".help-line b")].some((b) => b.textContent.trim() === k)), "둘째 카드 ? 설명 항목");
  const b1 = first.querySelector(".help-btn"), b2 = second.querySelector(".help-btn");
  ok(b1.getAttribute("aria-label") !== b2.getAttribute("aria-label") && b1.getAttribute("aria-controls") === h1.id && b2.getAttribute("aria-controls") === h2.id && h1.id !== h2.id, "?의 접근성 이름/aria-controls가 카드마다 다르다");
  ok(page.querySelectorAll(".help-text div, .help-text p").length === 0, "말풍선 안에 div/p 없음");

  // Scenario 5: 작가/태그 관리 화면에는 동기화 버튼·상태 문구가 없다(옮겼다)
  const reg = $("page-registry");
  ok(!reg.querySelector("#btn-resync-registry") && !reg.querySelector("#registry-resync-status") && !reg.querySelector(".registry-resync-row"), "작가/태그 관리에는 동기화 버튼이 없다");

  // Scenario 6: 버튼을 누르면 요청이 가고, 수동 실행 화면의 상태 갱신이 배지와 한 줄 문구를 보여 준다
  $("btn-resync-registry").click(); await idle();
  ok(calls.some((c) => c.url === "/api/registry/resync" && c.method === "POST"), "동기화 요청을 보냄");
  registry = { status: "running", log: ["2026-11-03T01:00:00+00:00 — 작가/태그 재동기화 시작", "2026-11-03T01:00:30+00:00 — 카카오 상태 확인 40/105개 진행"] };
  run("refreshJobStatus();"); await idle();
  ok($("registry-status-badge").textContent === "실행 중" && $("registry-resync-status").textContent === "동기화 중... 카카오 상태 확인 40/105개 진행", "실행 중 표시: " + $("registry-status-badge").textContent + " / " + $("registry-resync-status").textContent);
  registry = { status: "success", log: [] };
  run("refreshJobStatus();"); await idle();
  ok($("registry-status-badge").textContent === "성공" && $("registry-resync-status").textContent === "완료됨", "끝나면 성공/완료됨");

  // Scenario 7: 줄 맨 끝의 ? 말풍선은 오른쪽 끝에 맞춰 펼친다(넓은 화면에서 오른쪽 밖으로 넘치지 않게)
  const css = require("fs").readFileSync(require("path").join(__dirname, "../../app/static/style.css"), "utf8").replace(/\s+/g, " ");
  ok(/@media \(min-width: 641px\) \{[^@]*\.manual-run-buttons \.help-text \{ left: auto; right: 0; \}/.test(css), "넓은 화면: 말풍선을 ? 오른쪽 끝에 맞춘다");

  // Scenario 8: 동기화 요청이 거절/실패하면 예외가 처리되지 않은 채 남지 않고 다른 버튼처럼 알림창으로 안내한다
  const realFetch = w.fetch;
  w.fetch = async (url, opts = {}) => {
    if (String(url) === "/api/registry/resync" && opts.method === "POST") return { ok: false, status: 409, json: async () => ({ detail: "이미 동기화가 진행 중입니다." }) };
    return realFetch(url, opts);
  };
  $("btn-resync-registry").click(); await idle(); await idle();
  ok(w.__alerts.some((m) => m.includes("이미 동기화가 진행 중입니다")), "실패 사유 안내: " + w.__alerts);
  w.fetch = realFetch;

  // Scenario 9: 다른 탭에 갔다가 수동 실행 탭으로 돌아오면 상태를 다시 불러오고 갱신을 이어 간다(작가/태그 동기화가 돌고 있으면 최신 진행 문구)
  registry = { status: "running", log: ["2026-11-03T02:00:00+00:00 — 카카오 상태 확인 80/105개 진행"] };
  run("switchToTab('history');"); await idle();
  run("switchToTab('manual-run');"); await idle();
  ok($("registry-status-badge").textContent === "실행 중" && $("registry-resync-status").textContent === "동기화 중... 카카오 상태 확인 80/105개 진행", "탭에 돌아오면 최신 상태: " + $("registry-resync-status").textContent);
  run("stopJobPolling();");

  // Scenario 10: 한 번도 실행하지 않아 서버가 registry 상태를 내려주지 않아도 예외 없이 "대기"와 빈 문구로 남는다
  const idleDoc = makeApp({ "/api/jobs/status": () => ({}) }); await idle();
  idleDoc.run("refreshJobStatus();"); await idle();
  const d2 = idleDoc.w.document;
  ok(d2.getElementById("registry-status-badge").textContent === "대기" && d2.getElementById("registry-resync-status").textContent === "", "registry 상태가 없으면 대기/빈 문구");
  done();
})();
