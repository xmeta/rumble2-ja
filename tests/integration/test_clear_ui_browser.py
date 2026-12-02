"""End-to-end browser UI test: optional Clear handles WAV without backend Inworld."""
from __future__ import annotations

import struct
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
EDGE=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
URL="http://127.0.0.1:18935"
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=EDGE,headless=True)
    ctx=browser.new_context(viewport={"width":1240,"height":980})
    page=ctx.new_page()
    page.set_default_timeout(150000)
    errors=[]
    uploads=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    def receive_upload(route):
        data=route.request.post_data_buffer
        begin=data.index(b'RIFF')
        rate=struct.unpack_from('<I',data,begin+24)[0]
        marker=data.index(b'name="noise_reduction"')
        options=data[marker:marker+65]
        uploads.append({"sample_rate":rate,"has_clean_name":b'-clear.wav' in data,
                        "backend_inworld":b'\r\n\r\ntrue' in options})
        route.fulfill(status=202,content_type="application/json",body='{"job_id":"fakeclear"}')
    page.route("**/api/transcribe",receive_upload)
    page.route("**/api/jobs/fakeclear",lambda route:route.fulfill(status=200,
        content_type="application/json",
        body='{"state":"done","progress":100,"message":"完了","duration":2.1,"text":"今日はいい天気だ。"}'))
    assert page.goto(URL,wait_until="domcontentloaded",timeout=30000).status==200
    toggle=page.locator('#asrNoiseReduction')
    assert not toggle.is_checked()
    assert page.locator('#asrNoiseModel').input_value()=='inworld'
    toggle.check()
    page.locator('#asrNoiseModel').select_option('clear')
    assert page.locator('#clearLicenseNote').is_visible()
    page.locator('#fileInput').set_input_files(str(ROOT/'testdata/short-ja.wav'))
    page.locator('#start').click()
    page.wait_for_function("() => document.querySelector('#error').textContent.length>0")
    assert '同意' in page.locator('#error').inner_text()
    assert not uploads
    page.locator('#asrClearAgreement').check()
    page.locator('#start').click()
    page.wait_for_function("() => document.querySelector('#statusText').textContent==='完了' || document.querySelector('#error').textContent.length>0",timeout=150000)
    assert not page.locator('#error').inner_text(),page.locator('#error').inner_text()
    assert uploads==[{"sample_rate":16000,"has_clean_name":True,"backend_inworld":False}],uploads
    assert page.locator('#result').input_value()=='今日はいい天気だ。'
    assert not errors,errors
    print('CLEAR_BROWSER_FILE_UI_OK',uploads,flush=True)
    browser.close()
