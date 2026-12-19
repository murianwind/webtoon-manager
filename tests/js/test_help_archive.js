// 아카이빙 화면: 카드/소제목/항목 설명을 ? 팝업으로 옮긴다(공용 부품은 test_help_popup.js).
// 사용 안내 카드(#archive-disabled-guide)는 기능이 꺼져 있을 때 설정 방법을 알려 주는 본문이라 화면에 그대로 둔다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const { w } = makeApp({}); await idle();
  const doc = w.document, page = doc.getElementById("page-archive");
  const main = doc.getElementById("archive-main-content");

  // 설명이 들어갈 곳: [제목/라벨 텍스트, 구조 선택자, 팝업에 있어야 할 문구들]
  const spec = [
    { name: "아카이빙 대상", head: ".card-title", title: "h2", phrases: ["마지막 회차는 남기고", "그릇 폴더"] },
    { name: "아카이빙 공통 설정", head: ".card-title", title: "h2", phrases: ["모두에 똑같이 적용"] },
    { name: "같은 이름 파일 처리", head: ".card-title", title: "h3", phrases: ["같은 이름의 파일이 이미 있을 때", "항상 덮어씁니다"] },
    { name: "파일명 변경 설정", head: ".card-title", title: "h3", phrases: ["원하는 모양으로 바꿉니다"] },
    { name: "파일명 변경 프리셋", head: ".field-head", title: "label", phrases: ["폴더 일괄 이동에서는 프리셋을 선택했을 때만"] },
    { name: "선택한 프리셋 편집", head: ".field-head", title: "label", phrases: ["회차 zip 파일에만 적용", "비워두면 원본 파일명 그대로", "토큰 버튼을 눌러", "원본 파일명 그대로 이동됩니다"], exact: true },
    { name: "완결 자동이동 설정", head: ".card-title", title: "h2", phrases: ["실행 스케줄", "기본 그릇 폴더"] },
    { name: "폴더 일괄 이동", head: ".card-title", title: "h2", phrases: ["파일 단위", "함께 정리됩니다"] },
  ];
  const ids = new Set();
  for (const s of spec) {
    const t = [...main.querySelectorAll(`${s.head} > ${s.title}`)].find((e) => e.textContent.trim().startsWith(s.name));
    if (s.exact) ok(!!t && t.textContent.trim() === s.name, s.name + ": 라벨은 짧게(괄호 설명은 팝업 안으로): " + (t && t.textContent.trim()));
    ok(!!t, s.name + ": 제목/라벨이 " + s.head + " 안에 있다");
    if (!t) continue;
    const head = t.parentElement, btn = head.querySelector(".help-btn"), text = head.querySelector(".help-text");
    ok(!!btn && !!text && !t.contains(btn), s.name + ": ?는 제목/라벨 밖에 있다");
    if (!btn || !text) continue;
    ok(btn.getAttribute("aria-label") === s.name + " 도움말" && btn.getAttribute("aria-controls") === text.id && text.hidden && !!text.id, s.name + ": aria-label/aria-controls/닫힘");
    ok(s.phrases.every((p) => text.textContent.includes(p)), s.name + ": 설명 문구가 팝업 안에 있다");
    ids.add(text.id);
  }
  ok(ids.size === spec.length, `도움말 id는 서로 다르다(기대 ${spec.length}개, 실제 ${ids.size}개)`);

  // 펼쳐 둔 긴 설명이 남지 않는다(사용 안내 카드는 제외)
  const left = [...main.querySelectorAll("p.hint")].filter((p) => !p.closest(".help-text"));
  ok(left.length === 0, "펼친 긴 설명이 남지 않았다: " + left.map((p) => p.textContent.trim().slice(0, 20)));
  ok(!!doc.querySelector("#archive-disabled-guide p.hint"), "사용 안내 카드는 그대로 화면에 있다");
  ok(page.querySelectorAll(".help-text div, .help-text p").length === 0, "말풍선 안에 div/p 없음");

  // 아카이빙 화면의 ?도 공용 동작대로: 한 번에 하나만 열리고, Esc로 닫히고, aria-expanded가 갱신된다
  const btns = [...main.querySelectorAll(".help-btn")];
  const textOf = (b) => doc.getElementById(b.getAttribute("aria-controls"));
  btns[0].click();
  ok(!textOf(btns[0]).hidden && btns[0].getAttribute("aria-expanded") === "true", "첫 ?를 누르면 열린다");
  btns[1].click();
  ok(textOf(btns[0]).hidden && btns[0].getAttribute("aria-expanded") === "false" && !textOf(btns[1]).hidden, "다른 ?를 누르면 앞의 것은 닫히고 하나만 열려 있다");
  doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  ok(textOf(btns[1]).hidden && btns[1].getAttribute("aria-expanded") === "false", "Esc로 닫힌다");
  done();
})();
