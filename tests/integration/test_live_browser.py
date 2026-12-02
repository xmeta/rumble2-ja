"""Exercise live microphone UI using Edge's synthetic microphone audio."""
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

URL="http://127.0.0.1:18935"
EDGE=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
FAKE_WAV=str(Path(__file__).resolve().parents[2] / "testdata" / "short-ja.wav")
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        executable_path=EDGE,
        headless=True,
        args=["--use-fake-device-for-media-stream",
              "--use-fake-ui-for-media-stream",
              "--use-file-for-fake-audio-capture=" + FAKE_WAV,
              "--autoplay-policy=no-user-gesture-required"]
    )
    ctx=browser.new_context(permissions=["microphone"],viewport={"width":1240,"height":930})
    page=ctx.new_page()
    errs=[]
    page.on("pageerror",lambda e: errs.append(str(e)))
    page.on("console",lambda m: errs.append("console:"+m.text) if m.type=="error" else None)
    resp=page.goto(URL,wait_until="networkidle",timeout=20000)
    print("HTTP",resp.status,flush=True)
    page.locator("#tabLive").click()
    assert page.locator("#livePane").is_visible()
    page.locator("#liveStart").click()
    page.wait_for_function("() => !document.querySelector('#liveStop').disabled || document.querySelector('#error').textContent.length>0",timeout=25000)
    print("LIVE_START",page.locator("#liveMicStatus").inner_text(),flush=True)
    print("ERROR_START",page.locator("#error").inner_text(),flush=True)
    if page.locator("#error").inner_text():
        raise RuntimeError(page.locator("#error").inner_text())
    page.wait_for_timeout(7700)
    print("DURING",page.locator("#liveDetails").inner_text(),flush=True)
    print("TEXT_DURING",repr(page.locator("#result").input_value()),flush=True)
    page.locator("#liveStop").click()
    page.wait_for_function("() => !document.querySelector('#liveStop').disabled || document.querySelector('#liveMicStatus').textContent.includes('終了') || document.querySelector('#error').textContent.length>0",timeout=85000)
    # Completion is signalled by enabling liveStart and changing state to idle.
    page.wait_for_function("() => !document.querySelector('#liveStart').disabled || document.querySelector('#error').textContent.length>0",timeout=85000)
    print("FINAL_STATUS",page.locator("#statusText").inner_text(),flush=True)
    print("FINAL_TEXT",repr(page.locator("#result").input_value()),flush=True)
    print("COMMITTED",page.locator("#liveCommittedLabel").inner_text(),flush=True)
    print("DRAFT",page.locator("#liveDraftLabel").inner_text(),flush=True)
    print("JS_ERRORS",errs,flush=True)
    assert "確定済み" in page.locator("#liveCommittedLabel").inner_text()
    assert "暫定結果なし" in page.locator("#liveDraftLabel").inner_text()
    assert "今日は" in page.locator("#result").input_value()
    assert not page.locator("#error").inner_text(),page.locator("#error").inner_text()
    assert not errs,errs
    assert page.locator("#statusText").inner_text() == "文字起こし完了"
    print("BROWSER_LIVE_MIC_PASS",flush=True)
    browser.close()
