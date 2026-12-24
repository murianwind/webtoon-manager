// 사이트 전체 체크박스 모양 — 라운드 사각 박스 안에 사각 표시(채운 사각형). 브라우저 기본 체크박스를 쓰지 않고, 클래스 없이 모든 input[type=checkbox]에 적용된다(스크립트가 만드는 것 포함).
// jsdom은 모양을 그리지 못하므로 CSS 글자로 지킨다: 기본 모양 제거, 둥근 모서리, 체크 표시(::after), 켜짐/비활성/키보드 포커스 상태, 색은 변수만 쓴다.
const fs = require("fs");
const path = require("path");
const { ok, done } = require("./harness");
const css = fs.readFileSync(path.join(__dirname, "..", "..", "app", "static", "style.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const rule = (selector) => {
  const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const m = css.match(new RegExp("(?:^|\\})\\s*" + esc + "\\s*\\{([^}]*)\\}"));
  return m ? m[1] : null;
};

const base = rule('input[type="checkbox"]');
ok(base !== null, '전역 input[type="checkbox"] 규칙이 있다');
ok(/appearance:\s*none/.test(base) && /-webkit-appearance:\s*none/.test(base), "브라우저 기본 체크박스 모양을 끈다");
ok(/border-radius:\s*[4-8]px/.test(base) && /width:\s*18px/.test(base) && /height:\s*18px/.test(base), "18px 라운드 사각 박스");
ok(/border:\s*1\.5px solid var\(--muted\)/.test(base) && /background:\s*var\(--card\)/.test(base), "테두리와 바탕은 변수 색");
ok(/flex:\s*none/.test(base), "줄어들지 않는다(좁은 줄에서 찌그러지지 않게)");

const mark = rule('input[type="checkbox"]::after');
ok(mark !== null && /border-radius:\s*[1-3]px/.test(mark) && /background:\s*var\(--accent\)/.test(mark) && /transform:\s*scale\(0\)/.test(mark), "안쪽 사각 표시(::after) — 평소엔 숨김(scale 0), 색은 변수");
const on = rule('input[type="checkbox"]:checked');
const onMark = rule('input[type="checkbox"]:checked::after');
ok(on !== null && /border-color:\s*var\(--accent\)/.test(on) && onMark !== null && /transform:\s*scale\(1\)/.test(onMark), "켜지면 테두리가 강조색, 사각 표시가 나타난다");
const off = rule('input[type="checkbox"]:disabled');
ok(off !== null && /opacity:/.test(off) && /cursor:\s*not-allowed/.test(off), "비활성은 흐리게");
const focus = rule('input[type="checkbox"]:focus-visible');
ok(focus !== null && /outline:\s*2px solid var\(--select\)/.test(focus), "키보드 포커스 표시");

// 요일 칩 안의 체크박스는 칩 크기에 맞게 작게
const chip = rule(".day-chip input");
ok(chip !== null && /width:\s*14px/.test(chip) && /height:\s*14px/.test(chip), "요일 칩 안은 14px");
const chipMark = rule(".day-chip input::after");
ok(chipMark !== null && /width:\s*8px/.test(chipMark) && /height:\s*8px/.test(chipMark), "요일 칩 안의 사각 표시 8px");

// 카드 썸네일 위 선택 체크박스는 기존 위치 규칙을 유지하되 크기는 18px(전역과 같음)
ok(/\.webtoon-card-select\s*\{[^}]*position:\s*absolute/.test(css), "카드 선택 체크박스 위치 규칙 유지");

// 체크박스에 적용되는 모든 규칙(전역 규칙, 요일 칩, 카드 선택 등)이 기본 모양으로 되돌리거나 색을 직접 적지 않는다 — 색은 변수만
const checkboxRules = [...css.matchAll(/([^{}@]+)\{([^{}]*)\}/g)].map((m) => ({ selector: m[1].trim(), body: m[2] })).filter((r) => /checkbox|\.day-chip input|\.webtoon-card-select/.test(r.selector));
ok(checkboxRules.length >= 8, "체크박스용 규칙을 찾았다: " + checkboxRules.length);
const bad = checkboxRules.filter((r) => /accent-color|appearance:\s*(auto|checkbox)|#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/.test(r.body));
ok(bad.length === 0, "기본 모양으로 되돌리거나 색을 직접 적은 규칙이 없다: " + bad.map((r) => r.selector).join(" | "));

// 강제 색상 모드(Windows 고대비 등): 작성자 배경색이 바뀌어도 켜짐/꺼짐이 구분되도록 체크 표시를 시스템 색으로
const forced = css.match(/@media\s*\(forced-colors:\s*active\)\s*\{\s*input\[type="checkbox"\]::after\s*\{([^}]*)\}\s*\}/);
ok(!!forced && /background:\s*CanvasText/.test(forced[1]), "강제 색상 모드에서 체크 표시를 시스템 색(CanvasText)으로");
done();
