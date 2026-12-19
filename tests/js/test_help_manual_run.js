// 수동 실행 화면: 펼쳐져 있던 버튼 설명을 ? 팝업으로 옮긴다(공용 부품은 test_help_popup.js).
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const { w } = makeApp({}); await idle();
  const doc = w.document, page = doc.getElementById("page-manual-run");
  const rows = [...page.querySelectorAll(".manual-run-buttons")];

  // Scenario 1: 각 버튼 줄의 맨 끝(버튼 뒤)에 ?가 있고, 설명은 그 안에 한 줄씩 들어 있다(카드 구성은 test_manual_run_cards.js)
  ok(rows.length === 2 && rows.every((r) => r.lastElementChild.classList.contains("help")), "버튼 줄 맨 끝이 ?다(다른 화면처럼 제목/버튼 뒤)");
  const text = rows[0].lastElementChild.querySelector(".help-text");
  const lines = [...text.querySelectorAll(".help-line")];
  ok(lines.length === 4 && /^신작 스캔 실행/.test(lines[0].textContent.trim()) && /^빠른 상태 스캔/.test(lines[1].textContent.trim()) && /^메타 동기화/.test(lines[2].textContent.trim()) && /^작가\/태그 동기화/.test(lines[3].textContent.trim()), "설명 네 줄(신작 스캔 실행 / 빠른 상태 스캔 / 메타 동기화 / 작가/태그 동기화)");
  ok(text.textContent.includes("요일을 모르는 작품") && text.textContent.includes("새로 교체"), "설명 내용이 그대로 있다");
  const btn = rows[0].lastElementChild.querySelector(".help-btn");
  ok(btn.getAttribute("aria-label") === "조회·동기화 버튼 설명 도움말" && btn.getAttribute("aria-controls") === text.id && text.hidden, "접근성 이름·aria-controls·처음엔 닫힘");
  btn.click(); ok(!text.hidden, "누르면 열린다"); doc.body.click();

  // Scenario 2: 아카이빙 수동 실행 카드의 설명은 제목 옆 ?에 있다
  const card = doc.getElementById("archive-manual-select-list").closest(".settings-card");
  const aHelp = card.querySelector(".card-title .help-text");
  ok(!!aHelp && aHelp.textContent.includes("뷰어에서 읽은 회차만"), "아카이빙 수동 실행: 설명이 제목 옆 ? 안에 있다");
  ok(card.querySelector(".card-title .help-btn").getAttribute("aria-label") === "아카이빙 수동 실행 도움말", "접근성 이름");

  // Scenario 3: 경고/상태 문구는 화면에 그대로 있다, 펼친 긴 설명은 남지 않는다
  ok(!!doc.getElementById("archive-manual-full-move-warning") && !!doc.getElementById("archive-scheduled-note"), "완결 이동 경고와 정기 실행 안내(상태)는 그대로");
  const left = [...page.querySelectorAll("p.hint")].filter((p) => !p.closest(".help-text") && !["archive-manual-full-move-warning", "archive-scheduled-note"].includes(p.id));
  ok(left.length === 0, "펼쳐 둔 긴 설명이 없다: " + left.map((p) => p.textContent.trim().slice(0, 20)));
  ok(page.querySelectorAll(".help-text div, .help-text p").length === 0, "말풍선 안에 div/p가 없다");

  // Scenario 4: 버튼 줄 안의 ?는 버튼 규칙에 모양이 망가지지 않는다
  const css = require("fs").readFileSync(require("path").join(__dirname, "../../app/static/style.css"), "utf8");
  ok(/\.manual-run-buttons \.help-btn\s*\{[^}]*padding\s*:\s*0/.test(css) && /\.manual-run-buttons \.help\s*\{[^}]*margin-left\s*:\s*0/.test(css), "줄 안 ?의 padding/왼쪽 여백 규칙");
  done();
})();
