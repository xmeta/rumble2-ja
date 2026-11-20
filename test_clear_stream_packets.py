"""Clear's live adapter never exceeds the 1-second WebSocket audio limit."""
from playwright.sync_api import sync_playwright

EDGE=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=EDGE,headless=True)
    page=b.new_page()
    assert page.goto("http://127.0.0.1:18935",wait_until="domcontentloaded").ok
    result=page.evaluate("""async () => {
      const integration = await import('/static/clear-integration.js');
      const frames=[];
      const emulator={
        async enhanceClear(input){
          const out=new Float32Array(Math.round(input.length/3));
          for(let i=0;i<out.length;i++)out[i]=i/Math.max(1,out.length);
          return out;
        }
      };
      const errors=[];
      const stream=integration.createClearLiveStream(
        emulator,
        packet=>frames.push(new Float32Array(packet)),
        error=>errors.push(error.message)
      );
      const source=new Float32Array(7*48000+2500);
      for(let i=0;i<source.length;i++)source[i]=0.1;
      for(let i=0;i<source.length;i+=4096)
        stream.push(source.subarray(i,i+4096));
      await stream.finish();
      return {
        count:frames.length,
        lengths:frames.map(frame=>frame.length),
        total:frames.reduce((sum,frame)=>sum+frame.length,0),
        expected:Math.round(source.length/3),
        errors
      };
    }""")
    print("STREAM_PACKET_INTEGRITY",result,flush=True)
    assert not result["errors"]
    assert result["lengths"] and all(1<=x<=16000 for x in result["lengths"])
    assert result["total"]==result["expected"]
    b.close()
