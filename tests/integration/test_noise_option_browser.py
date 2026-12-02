"""Edge integration test: file-form ON/OFF switch reaches HTTP API."""
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
EDGE=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
URL="http://127.0.0.1:18935"
calls=[]

with sync_playwright() as playwright:
    browser=playwright.chromium.launch(executable_path=EDGE,headless=True)
    page=browser.new_page(viewport={"width":1150,"height":860})
    errors=[]
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def receive_upload(route):
        raw=route.request.post_data_buffer.decode("latin1")
        ix=raw.index('name="noise_reduction"')
        fragment=raw[ix:ix+62]
        flag="true" if "\r\n\r\ntrue" in fragment else "false"
        calls.append(flag)
        route.fulfill(status=202,content_type="application/json",
                      body=json.dumps({"job_id":"fake"}))

    page.route("**/api/transcribe",receive_upload)
    page.route("**/api/jobs/fake",lambda route:route.fulfill(
        status=200,content_type="application/json",
        body=json.dumps({"state":"done","progress":100,"message":"完了",
                         "duration":2.1,"text":"今日はいい天気だ。"})))
    assert page.goto(URL,wait_until="networkidle",timeout=30000).status==200
    toggle=page.locator("#asrNoiseReduction")
    assert not toggle.is_checked()
    page.locator("#fileInput").set_input_files(str(ROOT/"testdata"/"short-ja.wav"))
    page.locator("#start").click()
    page.wait_for_function("() => document.querySelector('#statusText').textContent==='完了'",timeout=16000)
    assert calls==["false"],calls
    assert not toggle.is_disabled()
    toggle.check()
    assert toggle.is_checked()
    page.locator("#start").click()
    page.wait_for_function("() => document.querySelector('#start').disabled===false",timeout=16000)
    assert calls==["false","true"],calls
    assert not errors,errors
    print("BROWSER_FILE_NOISE_ON_OFF_PASS",calls,flush=True)
    browser.close()
