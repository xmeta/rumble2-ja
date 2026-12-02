"""UI-only regression: late speech revises earlier Japanese text in-place."""
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:18935"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
BOOTSTRAP = r"""
class LocalFakeSocket {
  static OPEN = 1;
  constructor() {
    this.readyState = 0;
    this.bufferedAmount = 0;
    this.sent = [];
    window.__mockSocket = this;
    setTimeout(() => {
      this.readyState = LocalFakeSocket.OPEN;
      if (this.onopen) this.onopen();
    }, 25);
  }
  send(data) { this.sent.push(data); }
  close() { this.readyState = 3; if (this.onclose) this.onclose(); }
}
window.WebSocket = LocalFakeSocket;
window.__emitTranscript = obj => {
  window.__mockSocket.onmessage({data: JSON.stringify(obj)});
};
"""

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        executable_path=EDGE,
        headless=True,
        args=["--use-fake-device-for-media-stream",
              "--use-fake-ui-for-media-stream",
              "--autoplay-policy=no-user-gesture-required"],
    )
    ctx = browser.new_context(permissions=["microphone"], viewport={"width":1240, "height":930})
    page = ctx.new_page()
    errors = []
    page.on("pageerror",lambda err:errors.append(str(err)))
    page.add_init_script(BOOTSTRAP)
    response = page.goto(URL,wait_until="networkidle",timeout=25000)
    assert response.status == 200
    page.locator("#tabLive").click()
    assert not page.locator("#asrNoiseReduction").is_checked()
    page.locator("#asrNoiseReduction").check()
    page.locator("#asrNoiseModel").select_option("clear")
    page.locator("#asrClearAgreement").check()
    assert page.locator("#asrNoiseReduction").is_checked()
    page.locator("#asrAdvanced summary").click()
    page.locator("#asrVocabulary").fill("Silero VAD, D-BASE")
    page.locator("#asrDigits").uncheck()
    page.locator("#liveStart").click()
    page.wait_for_function("() => !!window.__mockSocket && window.__mockSocket.readyState === 1 && window.__mockSocket.sent.length > 0",timeout=25000)
    assert page.locator("#liveTranscriptState").is_visible()
    start_options = page.evaluate("() => JSON.parse(window.__mockSocket.sent[0])")
    assert start_options["vocabulary"] == "Silero VAD, D-BASE"
    assert start_options["filler"] is True
    assert start_options["digits"] is False
    assert start_options["final_pass"] is True
    assert start_options["noise_reduction"] is False
    assert start_options["sample_rate"] == 16000

    emit = lambda event: page.evaluate("(event) => window.__emitTranscript(event)", event)
    emit({"type":"partial","text":"今日は朝。","revision":1,"revised":False,
          "number":1,"audio_end_seconds":1.1,"processing_ms":120,"remaining":0})
    assert page.locator("#result").input_value()=="今日は朝。"
    assert page.locator("#liveDraftPreview").inner_text()=="今日は朝。"
    assert "暫定" in page.locator("#liveDraftLabel").inner_text()
    emit({"type":"partial","text":"今日はさ、えっとどうしようかな。","revision":2,
          "revised":True,"number":2,"audio_end_seconds":3.3,"processing_ms":240,"remaining":0})
    assert page.locator("#result").input_value()=="今日はさ、えっとどうしようかな。"
    assert "今日は朝" not in page.locator("#result").input_value()

    emit({"type":"commit","text":"今日はさ、えっとどうしようかな。","revision":2,"clips":2})
    assert page.locator("#result").input_value()=="今日はさ、えっとどうしようかな。"
    assert "暫定結果なし" in page.locator("#liveDraftLabel").inner_text()
    emit({"type":"partial","text":"次の発話。","revision":3,"revised":False,
          "number":3,"audio_end_seconds":6.2,"processing_ms":88,"remaining":0})
    assert page.locator("#result").input_value()=="今日はさ、えっとどうしようかな。\n次の発話。"
    emit({"type":"commit","text":"次の発話。","revision":3,"clips":1})
    emit({"type":"finished","segments":3,"revisions":3,"committed_windows":2})
    page.wait_for_function("() => !document.querySelector('#liveStart').disabled",timeout=20000)
    assert page.locator("#result").input_value()=="今日はさ、えっとどうしようかな。\n次の発話。"
    assert page.locator("#statusText").inner_text()=="文字起こし完了"
    assert not page.locator("#error").inner_text()
    assert not errors, errors
    print("BROWSER_CLEAR_LIVE_UI_PASS",repr(page.locator("#result").input_value()),flush=True)
    browser.close()
