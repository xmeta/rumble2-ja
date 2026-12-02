"""Smoke test of bundled official Clear browser SDK in local Edge WebView-compatible runtime."""
import time
from playwright.sync_api import sync_playwright

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
URL = "http://127.0.0.1:18935"
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=EDGE,headless=True,args=["--enable-features=WebAssemblyJSPI"])
    page=b.new_page()
    page.set_default_timeout(120000)
    errs=[]
    page.on("pageerror",lambda e: errs.append(str(e)))
    page.on("console",lambda e:print("JS_CONSOLE",e.type,e.text[:240],flush=True))
    page.on("requestfailed",lambda r: print("REQUEST_FAIL",r.url[:160],r.failure,flush=True))
    resp=page.goto(URL,timeout=30000,wait_until="domcontentloaded")
    assert resp.status==200
    print("PAGE_READY",flush=True)
    started=time.monotonic()
    result=page.evaluate("""async () => {
      const sdk=await import('/static/clear-assets/clear-web.js');
      const sample=new Float32Array(48000);
      for (let i=0;i<sample.length;i++) sample[i]=Math.sin(i*2*Math.PI*200/48000)*0.05;
      const cleaned=await sdk.enhanceClear(sample,48000);
      return {length:cleaned.length, peak:Math.max(...cleaned.slice(0,2000))};
    }""")
    print("CLEAR_BROWSER_OK",result,"ELAPSED",round(time.monotonic()-started,2),"ERRORS",errs,flush=True)
    b.close()
