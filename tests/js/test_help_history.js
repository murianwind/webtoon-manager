// 이력 화면: 카드 설명과 보관 기간 설명을 ? 팝업으로 옮긴다(공용 부품은 test_help_popup.js).
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const { w } = makeApp({}); await idle();
  const doc = w.document, page = doc.getElementById("page-history");
  const cards = [...page.querySelectorAll(".settings-card")];
  const spec = [
    { title: "다운로드 이력", card: "#episode-history-list", retention: "episode-history-retention-days", delText: "받은 파일은 그대로", retText: "다운로드 실행 때마다" },
    { title: "실행 이력", card: "#job-history-list", retention: null, delText: "구독/작가 등록", retText: null },
    { title: "아카이빙 이력", card: "#archive-history-list", retention: "archive-history-retention-days", delText: "옮겨진 파일은 그대로", retText: "아카이빙 실행 때마다" },
  ];
  const ids = new Set(); let expectedIds = 0;
  for (const s of spec) {
    const card = page.querySelector(s.card).closest(".settings-card");
    const head = card.querySelector(".card-title");
    ok(!!head && head.querySelector("h2").textContent.trim() === s.title, s.title + ": 제목 옆 ? 구조(.card-title > h2 + help)");
    const btn = head.querySelector(".help-btn"), text = head.querySelector(".help-text");
    ok(btn.getAttribute("aria-label") === s.title + " 도움말" && btn.getAttribute("aria-controls") === text.id && text.hidden, s.title + ": 접근성 이름/aria-controls/닫힘");
    ok(text.textContent.includes(s.delText), s.title + ": 설명 문구 이동");
    ids.add(text.id); expectedIds++;
    if (!s.retention) {
      // 실행 이력의 보관 기간 라벨에는 원래 설명이 없었다 — 의도된 비대칭이라 ?가 없어야 한다
      const l = card.querySelector('label[for="job-history-retention-days"]');
      ok(!!l && !l.parentElement.querySelector(".help"), s.title + ": 보관 기간 라벨 옆에는 ?가 없다(원래 설명 없음)");
    }
    if (s.retention) {
      const label = card.querySelector(`label[for="${s.retention}"]`);
      const h = label.parentElement.querySelector(".help-text");
      ok(!!h && !label.contains(h) && h.textContent.includes(s.retText), s.title + ": 보관 기간 라벨 옆 ?(라벨 밖)");
      ok(label.parentElement.querySelector(".help-btn").getAttribute("aria-label") === s.title + " 보관 기간 도움말", s.title + ": 보관 기간 aria-label");
      ids.add(h.id); expectedIds++;
    }
  }
  ok(ids.size === expectedIds, `도움말 id는 서로 다르다(기대 ${expectedIds}개, 실제 ${ids.size}개)`);
  const left = [...page.querySelectorAll("p.hint")].filter((p) => !p.closest(".help-text"));
  ok(left.length === 0, "펼친 긴 설명이 남지 않았다: " + left.map((p) => p.textContent.trim().slice(0, 20)));
  ok(page.querySelectorAll(".help-text div, .help-text p").length === 0, "말풍선 안에 div/p 없음");
  ok(cards.length === spec.length, `이력 카드 수가 spec(${spec.length})과 같다 — 카드를 추가했다면 위 spec에도 추가: 실제 ${cards.length}`);

  // 이력 화면의 ?도 공용 동작대로: 한 번에 하나만 열리고, Esc로 닫히고, aria-expanded가 갱신된다
  const btns = [...page.querySelectorAll(".help-btn")];
  const textOf = (b) => doc.getElementById(b.getAttribute("aria-controls"));
  btns[0].click();
  ok(!textOf(btns[0]).hidden && btns[0].getAttribute("aria-expanded") === "true", "첫 ?를 누르면 열린다");
  btns[1].click();
  ok(textOf(btns[0]).hidden && btns[0].getAttribute("aria-expanded") === "false" && !textOf(btns[1]).hidden, "다른 ?를 누르면 앞의 것은 닫히고 하나만 열려 있다");
  doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  ok(textOf(btns[1]).hidden && btns[1].getAttribute("aria-expanded") === "false", "Esc로 닫힌다");
  done();
})();
