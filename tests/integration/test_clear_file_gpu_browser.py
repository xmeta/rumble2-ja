import os
from pathlib import Path
from playwright.sync_api import sync_playwright

EDGE=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
ROOT=Path(__file__).resolve().parents[2]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=EDGE,headless=True)
    page=browser.new_page()
    page.set_default_timeout(180000)
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    assert page.goto(os.environ.get('RUMBLE_TEST_BASE','http://127.0.0.1:18935'),wait_until='domcontentloaded',timeout=30000).ok
    if os.environ.get('RUMBLE_TEST_MODEL') == 'haas':
        page.locator('#asrModel').select_option('haas')
        assert page.locator('#language').is_disabled()
        assert page.locator('#asrFinalPass').is_disabled()
    page.locator('#asrNoiseReduction').check()
    page.locator('#asrNoiseModel').select_option('clear')
    page.locator('#asrClearAgreement').check()
    page.locator('#fileInput').set_input_files(str(ROOT/'testdata/short-ja.wav'))
    page.locator('#start').click()
    page.wait_for_function("() => document.querySelector('#statusText').textContent==='完了' || document.querySelector('#error').textContent.length>0",timeout=180000)
    error=page.locator('#error').inner_text()
    text=page.locator('#result').input_value()
    print('CLEAR_FILE_STATUS',page.locator('#statusText').inner_text(),flush=True)
    print('CLEAR_FILE_TEXT',repr(text),flush=True)
    print('CLEAR_FILE_ERROR',error,flush=True)
    assert not error,error
    assert '今日は' in text and '天気' in text
    assert not errors,errors
    if os.environ.get('RUMBLE_TEST_MODEL') == 'haas':
        assert 'Haas ONNX' in page.locator('#device').inner_text()
    print('CLEAR_REAL_FILE_ASR_PASS',flush=True)
    browser.close()
