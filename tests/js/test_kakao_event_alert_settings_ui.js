// 설정 > 카카오웹툰 관리 — "카카오 웹툰 이벤트 알림" 켜기/끄기. 화면을 열면 서버 값이 보이고, 바꾸면 서버에 저장한다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const server = { enabled: true, posts: [] };
  const { w, run } = makeApp({
    "/api/settings/kakao-event-alert": (opts) => {
      if (opts && opts.method === "POST" && server.fail) throw new Error("저장 실패");
      if (opts && opts.method === "POST") { const body = JSON.parse(opts.body); server.posts.push(body); server.enabled = body.enabled; }
      return { enabled: server.enabled };
    },
  });
  await idle();
  const box = w.document.getElementById("kakao-event-alert-toggle");
  ok(box.closest("#settings-card-kakao") !== null, "카카오웹툰 관리 카드에 있다");
  ok(w.document.getElementById("kakao-no-webhook-hint").textContent.includes("이벤트"), "웹훅이 없을 때 경고에 이벤트 알림도 있다");
  run("loadKakaoEventAlertSetting();"); await idle();
  ok(box.checked === true, "처음: 서버 값(켜짐)");
  box.checked = false; box.dispatchEvent(new w.Event("change")); await idle();
  ok(JSON.stringify(server.posts) === JSON.stringify([{ enabled: false }]), "끄면 저장: " + JSON.stringify(server.posts));
  server.enabled = false; box.checked = true; run("loadKakaoEventAlertSetting();"); await idle();
  ok(box.checked === false, "다시 열면 서버 값");
  // 설정 화면을 열면 값을 불러온다
  server.enabled = false; box.checked = true; run("loadSettingsPage();"); await idle();
  ok(box.checked === false, "설정 화면을 열면 서버 값이 보인다");

  // 저장 실패하면 되돌리고 이유를 보여 준다
  server.fail = true; box.checked = true; box.dispatchEvent(new w.Event("change")); await idle();
  ok(box.checked === false, "저장 실패: 원래 상태로");
  ok(w.document.getElementById("kakao-event-alert-save-result").textContent.includes("저장 실패"), "저장 실패: 이유 표시");
  done();
})();
