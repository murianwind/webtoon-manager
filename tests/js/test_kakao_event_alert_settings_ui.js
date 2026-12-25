// 설정 > 다운로드 리포트 — "카카오 웹툰 이벤트 알림" 켜기/끄기. 화면을 열면 서버 값이 보이고, 바꾸면 서버에 저장한다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const server = { enabled: true, posts: [] };
  const { w, run } = makeApp({
    "/api/settings/kakao-event-alert": (opts) => {
      if (opts && opts.method === "POST") { const body = JSON.parse(opts.body); server.posts.push(body); server.enabled = body.enabled; }
      return { enabled: server.enabled };
    },
  });
  await idle();
  const box = w.document.getElementById("kakao-event-alert-toggle");
  run("loadKakaoEventAlertSetting();"); await idle();
  ok(box.checked === true, "처음: 서버 값(켜짐)");
  box.checked = false; box.dispatchEvent(new w.Event("change")); await idle();
  ok(JSON.stringify(server.posts) === JSON.stringify([{ enabled: false }]), "끄면 저장: " + JSON.stringify(server.posts));
  server.enabled = false; box.checked = true; run("loadKakaoEventAlertSetting();"); await idle();
  ok(box.checked === false, "다시 열면 서버 값");
  done();
})();
