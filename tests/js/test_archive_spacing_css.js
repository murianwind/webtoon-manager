// 아카이빙 탭 여백/색 — 실제 화면에서 겹치거나 붙어 보였던 곳을 지킨다.
// 원인: 전역 .hint는 "제목(h2) 바로 밑에 끼워 넣는" 용도라 위쪽 여백이 음수(-8px)다. 같은 규칙을 h3 밑이나 버튼 밑의 설명에 그대로 쓰면 제목/버튼과 겹친다.
const fs = require("fs");
const path = require("path");
const { makeApp, sleep, idle, ok, done } = require("./harness");
const css = fs.readFileSync(path.join(__dirname, "..", "..", "app", "static", "style.css"), "utf8");
const rule = (selector) => {
  const m = css.match(new RegExp("(?:^|\\})\\s*" + selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\s*\\{([^}]*)\\}", "m"));
  return m ? m[1] : null;
};
const px = (decls, prop) => { const m = decls && decls.match(new RegExp("(?:^|;|\\s)" + prop + ":\\s*([^;]+)")); return m ? m[1].trim() : null; };
const marginBottom = (decls) => { const b = px(decls, "margin-bottom"); if (b) return parseFloat(b); const m = px(decls, "margin"); if (!m) return null; const p = m.split(/\s+/); return parseFloat(p.length === 1 ? p[0] : p.length === 2 ? p[0] : p[2]); };

(async () => {
  const { w } = makeApp({ "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" } }); await idle();
  const common = [...w.document.querySelectorAll("#archive-main-content > .settings-card")].find((c) => c.querySelector(".card-title > h2").textContent.trim() === "아카이빙 공통 설정");
  // Scenario 1: 공통 설정 안 소제목(h3)과 아래 내용 사이에 여백이 있다(설명은 ? 팝업으로 옮겨 펼친 .hint가 남지 않는다)
  ok(common.querySelectorAll("p.hint").length === 0, "공통 설정에는 펼친 설명(.hint)이 남지 않는다");
  ok(marginBottom(rule(".archive-common-section h3")) >= 6, "h3 아래 여백 6px 이상");
  // Scenario 2: 저장 버튼과 결과 문구를 한 줄(.archive-save-row)로 묶는다
  const saveBtn = w.document.getElementById("btn-save-archive-conflict");
  ok(saveBtn.parentElement.classList.contains("archive-save-row") && saveBtn.parentElement.contains(w.document.getElementById("archive-conflict-save-result")), "저장 버튼과 결과 문구가 한 줄로 묶임");
  // Scenario 3: 폴더 선택기 — 즐겨찾기 줄과 현재 위치 줄 사이, 현재 위치 줄과 폴더 목록 사이에 여백
  ok(marginBottom(rule(".folder-favorites-row")) >= 12, "즐겨찾기 줄 아래 여백 12px 이상: " + rule(".folder-favorites-row"));
  ok(marginBottom(rule(".folder-picker-path-row")) >= 6, "현재 위치 줄 아래 여백 6px 이상: " + rule(".folder-picker-path-row"));
  // Scenario 4: 즐겨찾기 버튼은 다른 흰 버튼과 구별되는 색(연한 색 배경)이 있다 — 배경이 카드색(흰색)이 아니다. 별 버튼도 연한 색
  const chipBg = px(rule(".folder-favorite-chip"), "background");
  ok(chipBg && !/var\(--card\)|#fff\b|#ffffff|white/i.test(chipBg), "즐겨찾기 버튼 배경색: " + chipBg);
  const starBg = px(rule(".folder-favorite-star"), "background");
  ok(starBg && !/var\(--card\)|#fff\b|#ffffff|white/i.test(starBg), "별 버튼 배경색: " + starBg);
  ok(!!rule(".folder-favorite-chip-active") && /border-color/.test(rule(".folder-favorite-chip-active")), "지금 위치의 즐겨찾기는 강조");
  // Scenario 5: 수동 실행의 초성 버튼 줄과 바로 밑 웹툰 선택 목록이 붙지 않는다 — 버튼 줄 위(14px)와 같은 여백
  const manualBar = w.document.getElementById("archive-manual-initial-bar");
  ok(manualBar.nextElementSibling === w.document.getElementById("archive-manual-select-list"), "초성 버튼 줄 바로 밑이 선택 목록");
  ok(marginBottom(rule("#archive-manual-initial-bar")) === 14, "초성 버튼 줄 아래 여백 14px: " + rule("#archive-manual-initial-bar"));
  done();
})();
