// "?" 도움말 버튼: 눌러서 설명을 말풍선으로 열고, 다시 누르거나 바깥을 누르거나 Esc를 누르면 닫는다.
// 마크업은 index.html에 미리 적혀 있다: <span class="help"><button class="help-btn">?</button><span class="help-text" hidden>설명</span></span>
// 이벤트는 문서 한 곳에서 받아서(위임; 다른 코드가 stopPropagation()으로 클릭을 막아도 바깥 클릭으로 닫히도록 capture 단계에서) 화면을 다시 그려도 항목마다 다시 달 필요가 없다. 말풍선 모양은 style.css의 .help-text.
// 열린 말풍선은 한 번에 하나뿐이다.
const HELP_OPEN_CLASS = "open";

function setHelpOpen(box, open) {
  box.classList.toggle(HELP_OPEN_CLASS, open);
  box.querySelector(".help-btn").setAttribute("aria-expanded", String(open));
  box.querySelector(".help-text").hidden = !open;
}

function closeOpenHelp() {
  const box = document.querySelector(`.help.${HELP_OPEN_CLASS}`);
  if (box) setHelpOpen(box, false);
  return box;
}

document.addEventListener("click", (event) => {
  const box = event.target.closest(".help");
  // 라벨 안에 들어 있어도 라벨이 입력칸을 눌러 주지(포커스/토글) 않게 한다
  if (box && box.closest("label")) event.preventDefault();
  if (!box) { closeOpenHelp(); return; } // 바깥을 누름
  if (!event.target.closest(".help-btn")) return; // 말풍선 안쪽(글자 선택 등)은 그대로 둔다
  const willOpen = !box.classList.contains(HELP_OPEN_CLASS);
  closeOpenHelp();
  if (willOpen) setHelpOpen(box, true);
}, true);

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const box = closeOpenHelp();
  if (!box) return;
  // 포커스가 다른 입력칸에 있으면 그대로 두고, 말풍선 안이거나 어디에도 없을 때만 ? 버튼으로 돌려준다
  const focused = document.activeElement;
  if (!focused || focused === document.body || box.contains(focused)) box.querySelector(".help-btn").focus();
});
