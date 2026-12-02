"""Exercise live microphone UI using Edge's synthetic microphone audio."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

URL=os.environ.get("RUMBLE_TEST_BASE","http://127.0.0.1:18935")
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
    page.on("console",lambda m: print("JS_CONSOLE",m.type,m.text[:180],flush=True) if m.type=="error" else None)
    resp=page.goto(URL,wait_until="networkidle",timeout=20000)
    print("HTTP",resp.status,flush=True)
    if os.environ.get('RUMBLE_TEST_MODEL') == 'haas':
        page.locator('#asrModel').select_option('haas')
        assert page.locator('#language').is_disabled()
    page.locator("#tabLive").click()
    assert page.locator("#livePane").is_visible()
    page.locator("#asrNoiseReduction").check()
    page.locator("#asrNoiseModel").select_option("clear")
    page.locator("#asrClearAgreement").check()
    page.locator("#liveStart").click()
    page.wait_for_function("() => document.querySelector('#liveMicStatus').textContent.includes('マイク録音中') || document.querySelector('#error').textContent.length>0",timeout=110000)
    print("LIVE_START",page.locator("#liveMicStatus").inner_text(),flush=True)
    print("ERROR_START",page.locator("#error").inner_text(),flush=True)
    if page.locator("#error").inner_text():
        raise RuntimeError(page.locator("#error").inner_text())
    page.wait_for_timeout(9000)
    print("DURING",page.locator("#liveDetails").inner_text(),flush=True)
    print("TEXT_DURING",repr(page.locator("#result").input_value()),flush=True)
    print("DEBUG_STATUS",page.locator("#statusText").inner_text(),flush=True)
    print("DEBUG_MIC",page.locator("#liveMicStatus").inner_text(),flush=True)
    print("DEBUG_ERROR",page.locator("#error").inner_text(),flush=True)
    print("DEBUG_BUTTONS",page.locator("#liveStop").is_disabled(),page.locator("#liveStart").is_disabled(),flush=True)
    if not page.locator("#liveStop").is_disabled():
        page.locator("#liveStop").click()
    else:
        page.wait_for_timeout(8000)
        print("DEBUG_LATER",page.locator("#statusText").inner_text(),page.locator("#error").inner_text(),flush=True)
        raise RuntimeError("LIVE_AUTOMATIC_STOP")
    page.wait_for_function("() => !document.querySelector('#liveStop').disabled || document.querySelector('#liveMicStatus').textContent.includes('終了') || document.querySelector('#error').textContent.length>0",timeout=150000)
    # Completion is signalled by enabling liveStart and changing state to idle.
    page.wait_for_function("() => !document.querySelector('#liveStart').disabled || document.querySelector('#error').textContent.length>0",timeout=150000)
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
    if os.environ.get('RUMBLE_TEST_MODEL') == 'haas':
        assert page.locator('#language').is_disabled()
        assert page.locator('#asrModel').is_enabled()
        assert 'Haas ONNX' in page.locator('#device').inner_text()
    assert page.locator("#statusText").inner_text() == "文字起こし完了"
    print("BROWSER_CLEAR_LIVE_MIC_PASS",flush=True)
    browser.close()
