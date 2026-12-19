// 작가/태그 관리 화면: 카드 위에 펼쳐져 있던 긴 설명을 카드 제목 옆 ? 팝업으로 옮긴다(공용 부품은 test_help_popup.js).
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const { w } = makeApp({ "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" } });
  await idle();
  const page = w.document.getElementById("page-registry");
  const cards = [...page.querySelectorAll(".settings-card")];
  const cardOf = (title) => cards.find((c) => (c.querySelector("h2") || { textContent: "" }).textContent.trim() === title);

  // Scenario 1: 작가 / 카카오웹툰 작가 카드의 설명은 제목 옆 ? 팝업 안에 있다 (내용은 그대로)
  for (const [title, phrase] of [["작가", "원작자가 등록되고"], ["카카오웹툰 작가", "카카오웹툰은 작가에 고유 ID가 없어서"]]) {
    const card = cardOf(title);
    const help = card && card.querySelector(".card-title .help-text");
    ok(!!help && help.textContent.replace(/\s+/g, " ").includes(phrase), `${title}: 설명이 제목 옆 ? 안에 있다`);
    const btn = card && card.querySelector(".card-title .help-btn");
    ok(!!btn && btn.getAttribute("aria-label") === `${title} 도움말` && help.hidden, `${title}: 항목 이름이 든 접근성 이름 + 처음엔 닫힘`);
    btn.click();
    ok(!help.hidden && btn.getAttribute("aria-expanded") === "true", `${title}: 누르면 열린다`);
    w.document.body.click();
  }
  // Scenario 1-1: 맨 위 "지금 전체 재동기화" 설명은 그 버튼 바로 옆 ? 안에 있다
  const resyncBtn = w.document.getElementById("btn-resync-registry");
  const resyncHelp = resyncBtn.nextElementSibling;
  ok(resyncHelp && resyncHelp.classList.contains("help") && resyncHelp.querySelector(".help-text").textContent.includes("작가/태그를 다시 채웁니다") && resyncHelp.querySelector(".help-btn").getAttribute("aria-label") === "전체 재동기화 도움말", "재동기화 설명은 버튼 옆 ? 안에 있다");

  // Scenario 2: 이 화면에는 펼쳐진 긴 설명(p.hint)이 남아 있지 않다
  ok(page.querySelectorAll("p.hint, p.field-hint").length === 0, "화면에 펼쳐 둔 설명이 없다: " + [...page.querySelectorAll("p.hint, p.field-hint")].map((p) => p.textContent.trim().slice(0, 20)));
  // Scenario 3: 설명이 없던 태그 카드는 ?가 없다
  ok(!cardOf("태그").querySelector(".help"), "설명이 없던 태그 카드에는 ?가 없다");
  done();
})();
