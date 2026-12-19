// 설정 화면의 긴 설명을 "?" 아이콘 + 말풍선 팝업으로 옮긴다(공용 부품).
// 규칙: 참고용 긴 설명은 ? 뒤로, 입력 범위 같은 짧은 안내·오류·경고·실행 결과·상태 문구는 화면에 그대로 둔다.
const fs = require("fs");
const path = require("path");
const { makeApp, sleep, idle, ok, done } = require("./harness");

const css = fs.readFileSync(path.join(__dirname, "..", "..", "app", "static", "style.css"), "utf8");
const cleanCss = css.replace(/\/\*[\s\S]*?\*\//g, "");
const rules = [...cleanCss.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ selector: m[1].trim(), body: m[2] }));
const bodyOf = (selector) => rules.filter((r) => r.selector.split(",").map((s) => s.trim()).includes(selector)).map((r) => r.body).join(" ");

(async () => {
  const { w } = makeApp({ "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" } });
  await idle();
  const doc = w.document;
  const $ = (id) => doc.getElementById(id);
  const settings = $("page-settings");
  const texts = () => [...settings.querySelectorAll(".help-text")];
  const helpOf = (phrase) => texts().find((t) => t.textContent.replace(/\s+/g, " ").includes(phrase));
  const key = (name) => doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: name, bubbles: true }));

  // ── Scenario 1: 공용 부품의 모양 — 모든 ? 버튼은 키보드/스크린리더로 쓸 수 있고, 설명은 처음에 닫혀 있다
  const buttons = [...settings.querySelectorAll(".help-btn")];
  ok(buttons.length >= 20, "설정 화면에 ? 버튼이 여러 개 있다: " + buttons.length);
  ok(buttons.every((b) => b.tagName === "BUTTON" && b.type === "button" && b.textContent.trim() === "?"), "모두 type=button인 ? 버튼(폼 제출 방지)");
  ok(buttons.every((b) => /\S 도움말$/.test(b.getAttribute("aria-label")) && b.getAttribute("aria-expanded") === "false"), "접근성 이름이 항목마다 다르다('○○ 도움말') + 처음엔 닫힘");
  ok(new Set(buttons.map((b) => b.getAttribute("aria-label"))).size === buttons.length, "접근성 이름이 서로 겹치지 않는다(어느 항목의 도움말인지 구분)");
  ok(buttons.every((b) => { const t = b.parentElement.querySelector(".help-text"); return !!t.id && b.getAttribute("aria-controls") === t.id; }), "aria-controls로 말풍선과 연결된다");
  ok(buttons.every((b) => !b.closest("label") && !b.closest("h1,h2,h3,h4")), "?는 라벨이나 제목 안에 없다(입력칸·제목의 접근성 이름이 오염되지 않고, 눌러도 입력칸이 반응하지 않는다)");
  ok(texts().every((t) => t.hidden && t.parentElement.classList.contains("help") && t.parentElement.contains(t.parentElement.querySelector(".help-btn"))), "설명은 처음엔 숨김이고 같은 .help 묶음 안에 버튼과 함께 있다");

  // ── Scenario 2: 눌러서 열고, 다시 눌러서 닫는다 (말풍선은 그 ? 옆에서 열린다)
  const first = buttons[0], firstBox = first.closest(".help");
  first.click();
  ok(first.getAttribute("aria-expanded") === "true" && firstBox.classList.contains("open") && !firstBox.querySelector(".help-text").hidden, "누르면 열린다");
  first.click();
  ok(first.getAttribute("aria-expanded") === "false" && !firstBox.classList.contains("open") && firstBox.querySelector(".help-text").hidden, "다시 누르면 닫힌다");

  // ── Scenario 3: 바깥을 누르거나 Esc를 누르면 닫히고, 팝업 안(글자 선택 등)을 누르면 닫히지 않는다
  first.click();
  firstBox.querySelector(".help-text").click();
  ok(first.getAttribute("aria-expanded") === "true", "팝업 안쪽을 눌러도 닫히지 않는다");
  doc.body.click();
  ok(first.getAttribute("aria-expanded") === "false", "바깥을 누르면 닫힌다");
  first.click();
  doc.activeElement && doc.activeElement.blur();
  key("Escape");
  ok(first.getAttribute("aria-expanded") === "false" && firstBox.querySelector(".help-text").hidden, "Esc로 닫힌다");
  ok(doc.activeElement === first, "Esc로 닫으면 포커스가 ? 버튼으로 돌아온다");
  key("Escape");
  ok(true, "열린 것이 없을 때 Esc를 눌러도 오류가 없다");

  // Esc: 포커스가 다른 입력칸에 있으면 그 자리에 둔다(말풍선만 닫는다)
  buttons[3].click();
  const other = $("pacing-cap"); other.focus();
  key("Escape");
  ok(buttons[3].getAttribute("aria-expanded") === "false" && doc.activeElement === other, "포커스가 다른 입력칸에 있을 때 Esc는 말풍선만 닫고 포커스는 그대로");

  // ── Scenario 4: 한 번에 하나만 열려 있다
  buttons[1].click(); buttons[2].click();
  ok(buttons[1].getAttribute("aria-expanded") === "false" && buttons[2].getAttribute("aria-expanded") === "true", "다른 ?를 누르면 앞의 것은 닫힌다");
  ok(settings.querySelectorAll(".help.open").length === 1, "열린 말풍선은 하나뿐");
  doc.body.click();

  // ── Scenario 5: ?를 눌러도 옆의 체크박스/입력이 바뀌지 않는다(라벨 안에 넣어서 체크가 뒤집히던 문제 방지)
  const rental = $("kakao-rental-auto-toggle"), before = rental.checked;
  const rentalHelp = rental.closest("#kakao-rental-auto-group").querySelector(".help-btn");
  ok(!!rentalHelp && !rentalHelp.closest("label"), "대여권 설정의 ?는 체크박스 라벨 밖에 있다");
  rentalHelp.click();
  ok(rental.checked === before, "? 버튼을 눌러도 체크박스는 그대로");
  doc.body.click();

  // ? 버튼을 눌러도 입력칸으로 포커스가 가거나 값이 바뀌지 않는다
  const cap = $("pacing-cap"), capHelp = cap.closest(".field-group").querySelector(".help-btn");
  cap.value = "5"; cap.blur();
  capHelp.click();
  ok(doc.activeElement !== cap && cap.value === "5", "입력칸 옆 ?를 눌러도 입력칸이 포커스를 가져가지 않는다");
  doc.body.click();

  // 말풍선이 열린 채 탭(카드 탭, 페이지 탭)을 눌러 옮기면 닫힌다
  buttons[0].click();
  settings.querySelector('.card-tab[data-tab="pacing"]').click();
  ok(settings.querySelectorAll(".help.open").length === 0, "열린 채로 카드 탭을 바꾸면 닫힌다");
  buttons[0].click();
  doc.querySelector("nav button, .tab-btn, [data-page]").click();
  ok(doc.querySelectorAll(".help.open").length === 0, "열린 채로 페이지 탭을 바꾸면 닫힌다");

  // 다른 코드가 stopPropagation()으로 클릭을 막는 버튼(이력 삭제 버튼 등)을 눌러도 열린 말풍선은 닫힌다
  const stopper = doc.createElement("button"); stopper.addEventListener("click", (e) => e.stopPropagation()); doc.body.appendChild(stopper);
  buttons[0].click();
  stopper.click();
  ok(buttons[0].getAttribute("aria-expanded") === "false" && doc.querySelectorAll(".help.open").length === 0, "stopPropagation 하는 버튼을 눌러도 말풍선이 닫힌다");
  stopper.remove();

  // ── Scenario 6: 설명 내용이 하나도 사라지지 않았고, 알맞은 자리(카드 제목/항목 이름 옆)에 있다
  const CARD = true;
  const EXPECT = [
    ["네이버와 카카오페이지를 서로 다른 폴더에 받을 수 있습니다", "#settings-panel-roots"],
    ["받을 회차는 이 폴더 안의 작품 폴더를 보고 정합니다", "#kakao-download-root-group"],
    ["쉬는 시간 동안 멈췄다가", "#settings-panel-pacing"],
    ["다운로드 스케줄은 여러 개 등록할 수 있고", '[data-panel="download_job"]'],
    ["아카이빙은 다운로드보다 최소 10분 뒤로만", '[data-panel="archive_job"]'],
    ['카카오페이지 작품도 네이버처럼 "구독"', "#settings-card-kakao", CARD],
    ["크롬에서 page.kakao.com에 로그인한 뒤", "#kp-cookie-json", "group"],
    ["기다무로 못 여는 회차", "#kakao-rental-auto-group"],
    ["기다무 충전 시각을 기억해 두고", "#waitfree-sync-group"],
    ["신작·완결·쿠키 알림과 다운로드 리포트를 받을 곳입니다", "#settings-card-discord", CARD],
    ["구독 카드의 뷰어 아이콘에 쓰는 주소입니다", "#settings-card-links", CARD],
    ["구독중인 웹툰 카드에서 바로 뷰어로 이동하는 아이콘", "#webtoon-server-url", "group"],
    ["뷰어 서버에 스캔을 시킵니다", ".viewer-scan-box"],
    ['항목마다 "목록 제외" 링크가 붙어서', "#app-public-base-url", "group"],
    ["받은/실패한 작품을 모아 디스코드로 보냅니다", "#settings-card-report", CARD],
    ["요일은 시작하는 날 기준이며", "#report-quiet-group"],
    ["이 시간 동안 새 다운로드가 없으면", "#report-batch-minutes", "group"],
    ["웹툰 전체목록에는 있지만 구독/제외 등록 안 된", "#report-unregistered-toggle", "group"],
    ["이 시각에 하루 한 번", "#list-alert-group"],
    ["연재 중(완결·휴재 아님)", "#stalled-group"],
    ["꺼두면 구독해도 작가/태그 관리 화면", "#author-auto-register-toggle", "card"],
    ["구독 이력이 있는데 지금 구독 중이 아닌 작품들을 정리합니다", "#unsubscribe-history-list", "card"],
    ["이전에 실수로 완전히 사라진 작품을", "#register-unsubscribed-title-id", "group"],
    ["백업에는 구독/제외 목록", "#backup-result", "card"],
  ];
  for (const [phrase, target, kind] of EXPECT) {
    const t = helpOf(phrase);
    ok(!!t, `설명이 ? 팝업 안에 있다: ${phrase}`);
    if (!t) continue;
    let container;
    if (kind === "group") container = $(target.slice(1)).closest(".field-group");
    else if (kind === "card") container = $(target.slice(1)).closest(".settings-card");
    else container = settings.querySelector(target);
    ok(!!container && container.contains(t), `"${phrase}" 설명은 ${target} 구역 안에 있다`);
    if (kind === CARD) ok(!!t.closest(".card-title") && !!t.closest(".card-title").querySelector("h2"), `"${phrase}" 설명은 카드 제목(h2) 옆의 ?다`);
  }
  const kakaoHelp = helpOf("받을 회차는 이 폴더 안의 작품 폴더를 보고 정합니다");
  ok(kakaoHelp.closest(".help").previousElementSibling.tagName === "LABEL" && kakaoHelp.closest(".field-head") !== null, "항목 설명은 그 항목 이름(label) 바로 옆(같은 .field-head 줄)에 붙는다");

  // ── Scenario 7: ? 뒤로 옮기지 않는 것 — 화면에 남은 안내는 허용 목록(경고·상태·짧은 입력 범위)뿐이다
  const ALLOWED_IDS = new Set(["kakao-no-webhook-hint", "pacing-default-note", "waitfree-schedule-empty", "discord-bot-status", "report-quiet-empty", "list-alert-quiet-hint", "stalled-off-hint"]);
  const ALLOWED_TEXT = ["0이면 제한 없이 한 번에 모두 받고 쉬지 않습니다", "0.5~120분(30초 이상)"];
  const leftover = [...settings.querySelectorAll("p.hint, p.field-hint")].filter((p) => !p.closest(".help-text") && !ALLOWED_IDS.has(p.id) && !ALLOWED_TEXT.some((s) => p.textContent.includes(s)));
  ok(leftover.length === 0, "긴 참고 설명이 화면에 남아 있지 않다: " + leftover.map((p) => (p.textContent || "").trim().slice(0, 30)).join(" | "));
  ok(["kakao-no-webhook-hint", "pacing-default-note", "waitfree-schedule-empty", "discord-bot-status", "report-quiet-empty", "list-alert-quiet-hint", "stalled-off-hint"].every((id) => !!$(id) && !$(id).closest(".help-text")), "상태·경고 문구(id로 코드가 켜고 끄는 것)는 그대로 화면에 있다");
  ok(!!settings.querySelector("#kakao-no-webhook-hint.warn"), "경고 문구는 경고 모양을 유지한다");

  // ── Scenario 8: 폴더 설정의 "현재 받는 폴더 — …" 한 줄은 각 폴더 줄과 중복이라 없어진다
  const roots = {
    base: "/webtoon_download", host_path: "D:\\W",
    naver: { path: "", effective: "/webtoon_download", effective_host: "D:\\W" },
    kakao: { path: "", effective: "/webtoon_download", effective_host: "D:\\W" },
  };
  const { w: w2 } = makeApp({
    "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/settings/download-roots": () => roots,
  });
  await idle();
  w2.eval("window.__p = loadSettingsPage();"); await w2.__p; await idle();
  const status2 = w2.document.getElementById("download-roots-status");
  ok(!status2.textContent.includes("현재 받는 폴더"), "폴더를 불러온 뒤에도 '현재 받는 폴더 — …' 줄이 없다: " + status2.textContent);
  ok(w2.document.getElementById("naver-download-root-picker").textContent.includes("D:\\W"), "경로는 각 폴더 줄에 그대로 보인다");
  w2.document.getElementById("btn-download-roots-save").click(); await idle();
  ok(status2.textContent === "저장했습니다.", "저장하면 '저장했습니다.'만 나온다: " + status2.textContent);
  // 서버가 저장하면서 값을 바꿔 돌려주면(경로 정리 등) 화면의 폴더 줄도 서버가 돌려준 값으로 보인다
  roots.naver = { path: "/webtoon_download/Naver", effective: "/webtoon_download/Naver", effective_host: "D:\\W\\Naver" };
  w2.document.getElementById("btn-download-roots-save").click(); await idle();
  ok(w2.document.getElementById("naver-download-root-picker").textContent.includes("D:\\W\\Naver"), "저장 뒤 폴더 줄이 서버가 돌려준 값을 보여 준다: " + w2.document.getElementById("naver-download-root-picker").textContent);

  // ── Scenario 9: 모양 규칙 — 다크 모드 색(변수)을 쓰고, 좁은 화면에서는 화면 가운데에서 열려 글이 넘치지 않는다
  const popCss = bodyOf(".help-text");
  ok(/position\s*:\s*(absolute|fixed)/.test(popCss) && /max-width\s*:/.test(popCss) && /overflow-y\s*:\s*auto/.test(popCss), "말풍선은 위로 뜨고 최대 너비가 있으며 긴 글은 안에서 스크롤: " + popCss.trim());
  ok(/var\(--/.test(popCss) && !/#[0-9a-fA-F]{3,6}\b/.test(popCss), "색은 CSS 변수만 쓴다(다크 모드 호환)");
  ok(/var\(--/.test(bodyOf(".help-btn")) && !/#[0-9a-fA-F]{3,6}\b/.test(bodyOf(".help-btn")), "? 버튼 색도 CSS 변수");
  ok(/@media[^{]*max-width[^{]*\{[^@]*\.help-text[^{]*\{[^}]*position\s*:\s*fixed/.test(cleanCss), "좁은 화면(@media)에서는 position: fixed로 화면 가운데에 연다");

  // ── Scenario 9-1: 말풍선 안에는 블록 요소(div/p)를 넣지 않는다 — .help-text는 span(구문 요소)이라서
  ok(doc.querySelectorAll(".help-text div, .help-text p").length === 0, "모든 .help-text 안에 div/p가 없다");

  // ── Scenario 9-2: 말풍선 안에 항목이 여러 개면 항목 사이에 구분선이 있다(항목끼리 구분이 안 된다는 불편)
  // 숨겨진 항목(.hidden)은 세지 않는다 — 앞 항목이 숨겨져 있어도 보이는 첫 항목 위에는 선이 없고, 보이는 항목 뒤의 보이는 항목에만 선이 그려진다
  const sepCss = bodyOf(".help-text .help-line:not(.hidden) ~ .help-line:not(.hidden)");
  ok(/border-top\s*:\s*1px\s+solid\s+var\(--border\)/.test(sepCss) && /margin-top\s*:/.test(sepCss) && /padding-top\s*:/.test(sepCss), "항목 사이 구분선(연한 선 + 위아래 여백, 색은 변수): " + sepCss);
  ok(bodyOf(".help-text .help-line + .help-line") === "", "숨긴 항목이 섞여도 어긋나지 않도록 단순 이웃(+) 규칙은 쓰지 않는다");
  // 항목은 모두 말풍선의 바로 아래 자식이어야(형제 선택자가 적용되려면) 한다 — 여러 항목 말풍선이 있는 한 확인
  const multi = [...doc.querySelectorAll(".help-text")].filter((t) => t.querySelectorAll(".help-line").length > 1);
  ok(multi.length > 0 && multi.every((t) => [...t.querySelectorAll(".help-line")].every((l) => l.parentElement === t)), `여러 항목 말풍선 ${multi.length}개 — 항목은 모두 말풍선의 바로 아래 자식이다`);
  // 실제로 숨김 항목을 쓰는 말풍선(카카오 수동 다운로드)이 있다 — 위 규칙이 필요한 이유
  ok(multi.some((t) => t.querySelector(".help-line.hidden")), "숨김 항목이 섞인 여러 항목 말풍선이 실제로 있다");

  // ── Scenario 10: 죽은 코드 없음 — 쓰지 않게 된 낡은 규칙/함수가 남아 있지 않다
  const html = fs.readFileSync(path.join(__dirname, "..", "..", "app", "static", "index.html"), "utf8");
  const js = fs.readFileSync(path.join(__dirname, "..", "..", "app", "static", "js", "73-settings-kakao-roots.js"), "utf8");
  ok(!js.includes("downloadRootsStatusText"), "쓰지 않는 downloadRootsStatusText 함수가 남아 있지 않다");
  ok(/<script src="\/js\/16-help-popup\.js"><\/script>/.test(html), "공용 부품 스크립트가 index.html에 로드된다");
  done();
})();
