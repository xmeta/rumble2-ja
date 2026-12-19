'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');

const page=fs.readFileSync('static/app.js','utf8');
const reply=(data,status=200)=>({ok:status===200,status,json:async()=>data});
const running={state:'running',message:'working',progress:20};
const done={state:'done',progress:100,text:'確定'};
const flush=async()=>{for(let i=0;i<14;i++)await Promise.resolve();};

function fixture(handler){
  const els=new Map(),timers=new Map(),calls=[];
  let seq=0, saved;
  const el=id=>{
    if(!els.has(id))els.set(id,{style:{}, value:'',files:[],hidden:id==='recheckJob',
      addEventListener(){},querySelector(){return el('option');},remove(){},click(){saved=this.download;}});
    return els.get(id);
  };
  const ctx=vm.createContext({
    document:{getElementById:el,createElement:()=>el('link'),body:{append(){}}},
    FormData:class{append(){}}, AbortController, Blob, URL,
    fetch:async(path,options)=>{
      if(path.startsWith('/api/health'))return reply({rumble_available:true,clear_available:true});
      calls.push([path,options?.method||'GET']);
      const response=await handler(path,options);
      const id=/^\/api\/jobs\/([^/]+)$/.exec(path)?.[1];
      return id ? {...response,json:async()=>({id,...await response.json()})} : response;
    },
    setTimeout(fn,delay){timers.set(++seq,{fn,delay});return seq;},
    clearTimeout(id){timers.delete(id);},
  });
  vm.runInContext(page,ctx);
  return {el,calls,choose:name=>vm.runInContext('chooseFile({name:"'+name+'"})',ctx),
    run:code=>vm.runInContext(code,ctx), saved:()=>saved,
    async tick(delay){const entry=[...timers].find(([,t])=>delay===undefined?t.delay<8000:t.delay===delay);assert.ok(entry);timers.delete(entry[0]);await entry[1].fn();}};
}

test('retry exhaustion, then same-ID manual recovery without another POST',async()=>{
  let gets=0;
  const h=fixture((path)=>{
    if(path==='/api/transcribe')return reply({job_id:'original'});
    assert.equal(path,'/api/jobs/original');
    if(++gets===1)return reply(running);
    if(gets<=5)throw Error('offline');
    return reply(done);
  });
  await flush();h.choose('first.wav');await h.el('start').onclick();
  for(let i=0;i<4;i++)await h.tick();
  assert.equal(h.el('recheckJob').hidden,false);
  await h.el('start').onclick(); // cannot submit while the original job is known
  h.el('recheckJob').onclick();await flush();
  assert.equal(h.calls.filter(([,m])=>m==='POST').length,1);
  assert.equal(h.el('result').value,'確定');
  assert.equal(h.el('copy').disabled,false);
  h.choose('other.wav');h.el('download').onclick();
  assert.equal(h.saved(),'first.txt');
});

test('404 retains prior text and name while recovery releases the controls',async()=>{
  let posts=0;
  const h=fixture(path=>path==='/api/transcribe'?reply({job_id:String(++posts)}):
    path.endsWith('/1')?reply(done):reply({},404));
  await flush();h.choose('first.wav');await h.el('start').onclick();
  h.choose('next.wav');await h.el('start').onclick();
  assert.match(h.el('error').textContent,/見つかりません/);
  assert.match(h.el('resultSource').textContent,/前回/);
  assert.equal(h.el('start').disabled,false);
  assert.equal(h.el('result').value,'確定');
  h.el('download').onclick();assert.equal(h.saved(),'first.txt');
});

test('one inflight GET; a delayed response for superseded context cannot commit',async()=>{
  let respond;
  const h=fixture(path=>path==='/api/transcribe'?reply({job_id:'old'}):
    new Promise(resolve=>{respond=resolve;}));
  await flush();h.choose('first.wav');
  const pending=h.el('start').onclick();await flush();
  await h.run('pollJob(job)');
  assert.equal(h.calls.filter(([,m])=>m==='GET').length,1);
  h.run('finishJob(job); job={id:"new"}; $("result").value="保持"');
  respond(reply(done));await pending;
  assert.equal(h.el('result').value,'保持');
});

test('unknown submission is not replayed',async()=>{
  const h=fixture(()=>{throw Error('offline');});
  await flush();h.choose('first.wav');await h.el('start').onclick();
  assert.equal(h.calls.length,1);
  assert.match(h.el('error').textContent,/自動で再送しません/);
});

test('cancellation keeps the prior result and stops polling on terminal state',async()=>{
  let posts=0,cancelled=false;
  const h=fixture(path=>{
    if(path==='/api/transcribe')return reply({job_id:String(++posts)});
    if(path.endsWith('/1'))return reply(done);
    if(path.endsWith('/cancel')){cancelled=true;return reply(running);}
    return reply(cancelled?{state:'cancelled',progress:25,text:'暫定'}:running);
  });
  await flush();h.choose('first.wav');await h.el('start').onclick();
  h.choose('second.wav');await h.el('start').onclick();
  await h.el('cancel').onclick();
  assert.equal(h.el('start').disabled,true);
  await h.tick();
  assert.equal(h.el('result').value,'確定');
  assert.equal(h.el('start').disabled,false);
  assert.match(h.el('error').textContent,/中止/);
  assert.equal(h.run('job'),null);
});

test('timed-out GET is aborted before scheduling the next attempt',async()=>{
  let gets=0;
  const h=fixture((path,options)=>{
    if(path==='/api/transcribe')return reply({job_id:'same'});
    if(++gets===2)return reply(done);
    return new Promise((_,reject)=>options.signal.addEventListener('abort',()=>reject(Error('aborted'))));
  });
  await flush();h.choose('first.wav');const pending=h.el('start').onclick();
  await flush();await h.tick(8000);await pending;await h.tick();
  assert.equal(gets,2);
  assert.equal(h.el('result').value,'確定');
});

test('cancel while awaiting submission defers one cancel to the confirmed job',async()=>{
  let submit;
  let cancelled=false;
  const h=fixture((path)=>{
    if(path==='/api/transcribe')return new Promise(resolve=>{submit=resolve;});
    if(path==='/api/jobs/same/cancel'){cancelled=true;return reply(running);}
    assert.equal(path,'/api/jobs/same');
    return reply(cancelled?{state:'cancelled',progress:0}:running);
  });
  await flush();h.choose('first.wav');const pending=h.el('start').onclick();
  await flush();h.el('cancel').onclick();h.el('cancel').onclick();
  assert.deepEqual(h.calls,[['/api/transcribe','POST']]);
  submit(reply({job_id:'same'}));await pending;
  assert.deepEqual(h.calls,[['/api/transcribe','POST'],['/api/jobs/same/cancel','POST'],['/api/jobs/same','GET']]);
  assert.match(h.el('error').textContent,/中止/);
});

test('cancel after retry exhaustion resumes GET to observe terminal state',async()=>{
  let cancelled=false;
  const h=fixture(path=>{
    if(path==='/api/transcribe')return reply({job_id:'same'});
    if(path==='/api/jobs/same/cancel'){cancelled=true;return reply(running);}
    if(!cancelled)throw Error('offline');
    return reply({state:'cancelled',progress:0});
  });
  await flush();h.choose('first.wav');await h.el('start').onclick();
  for(let i=0;i<3;i++)await h.tick();
  assert.equal(h.el('recheckJob').hidden,false);
  await h.el('cancel').onclick();await flush();
  assert.equal(h.run('job'),null);
  assert.equal(h.el('recheckJob').hidden,true);
  assert.match(h.el('error').textContent,/中止/);
  assert.equal(h.calls.filter(([,m])=>m==='POST').length,2);
});

test('cancel while submission outcome is unknown does not send another POST',async()=>{
  let fail;
  const h=fixture(()=>new Promise((_,reject)=>{fail=reject;}));
  await flush();h.choose('first.wav');const pending=h.el('start').onclick();
  await flush();h.el('cancel').onclick();fail(Error('offline'));await pending;
  assert.deepEqual(h.calls,[['/api/transcribe','POST']]);
  assert.match(h.el('error').textContent,/処理が始まっている可能性/);
});
