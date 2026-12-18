'use strict';
const $=id=>document.getElementById(id);
let selectedFile=null, recorder=null, micStream=null, parts=[], recordingStart=0, clock=null, jobId=null, polling=null, previewUrl=null, busy=false, clearCancelRequested=false;
function noiseSettings(){
  const enabled=$('asrNoiseReduction').checked;
  const clear=$('asrNoiseModel').value==='clear';
  $('clearAgreementRow').hidden=!clear;
  $('clearLicenseNote').hidden=!clear;
  if(!enabled) $('noiseReductionInfo').textContent='ノイズ除去OFF：従来どおり音声をそのまま認識します。';
  else if(clear) $('noiseReductionInfo').textContent='Clearは約49MBのモデルをブラウザで実行します。録音は10分まで。ライブは約2秒単位で処理するため遅延があります。';
  else $('noiseReductionInfo').textContent='Inworldは48kHzでノイズ除去します。VRAMが10GiB以下ならCPUで処理し、時間がかかる場合があります。';
}
function validateClear(){
  if($('asrNoiseReduction').checked && $('asrNoiseModel').value==='clear' && !$('asrClearAgreement').checked)
    throw Error('Clearの利用条件とライセンス確認の通信について確認し、同意欄をチェックしてください。');
}
$('asrNoiseReduction').addEventListener('change',noiseSettings);
$('asrNoiseModel').addEventListener('change',noiseSettings);
noiseSettings();
function error(msg){$('error').textContent=msg||'';}
function status(msg, pct){$('statusText').textContent=msg;$('progressValue').textContent=pct+'%';$('bar').style.width=pct+'%';}
function updateAsrModel(){
  const haas=$('asrModel').value==='haas';
  const v15=$('asrModel').value==='haas_v15';
  if(haas||v15)$('language').value='ja';
  $('language').disabled=busy||haas||v15;
  for(const id of ['asrFiller','asrDigits','asrFinalPass'])$(id).disabled=busy||haas||v15;
  for(const id of ['asrVerbatim','asrVocabulary'])$(id).disabled=busy||haas;
  $('asrFocusRow').hidden=!v15;
  $('asrFocusFile').disabled=busy||!v15;
  // This checkbox is the common verbatim/intended control for v1.5;
  // leave it enabled on v1.5 and freeze only settings unsupported by the model.
  $('asrModelInfo').textContent=v15?'日本語専用・CPU推論。言い直しを残す（逐語）/整文、単語辞書を設定できます。':haas?'日本語専用・CPU推論。Rumble専用の詳細設定は適用されません。':'Rumbleの認識設定を利用できます。';
}
function modelHealth(){return '/api/health?model='+encodeURIComponent($('asrModel').value);}
let modelDlTimer=null, latestModelHealth=null, modelDlPending=false, healthRequest=0;
function recognitionBlocked(){
  if(!latestModelHealth||modelDlPending||latestModelHealth.model_download?.active)return true;
  const model=$('asrModel').value;
  return model==='haas'?!latestModelHealth.haas_available:model==='haas_v15'?!latestModelHealth.haas_v15_available:!latestModelHealth.rumble_available;
}
function updateRecognitionButtons(){
  $('start').disabled=busy||!selectedFile||recognitionBlocked();
  $('liveStart').disabled=busy||recognitionBlocked();
}
function syncModelButtons(d){
  latestModelHealth=d;
  const dl=d.model_download||{};
  const haasSelected=$('asrModel').value==='haas';
  const v15Selected=$('asrModel').value==='haas_v15';
  const locked=!!dl.active||modelDlPending||busy;
  updateAsrModel();
  noiseSettings();
  $('downloadRumbleBtn').hidden=haasSelected||v15Selected||!!d.rumble_available;
  $('downloadRumbleBtn').disabled=locked;
  if(!haasSelected&&!v15Selected){
    $('asrModelInfo').textContent=d.rumble_available?'Rumble-2-Flash 取得済み。ローカルで認識します。':(dl.active&&dl.target==='rumble')?'Rumble-2-Flashをダウンロードしています…':'Rumble-2-Flashが未取得です。下のボタンからダウンロードしてください。';
  }
  $('downloadHaasBtn').hidden=!(haasSelected&&!d.haas_available);
  $('downloadHaasBtn').disabled=locked;
  $('downloadHaasV15Btn').hidden=!(v15Selected&&!d.haas_v15_available);
  $('downloadHaasV15Btn').disabled=locked;
  if(v15Selected){
    $('asrModelInfo').textContent=d.haas_v15_available?'Haas-ja-v1.5取得済み。逐語/整文と辞書を利用できます。':(dl.active&&dl.target==='haas_v15')?'Haas-ja-v1.5をダウンロードしています…':'Haas-ja-v1.5が未配置です。下のボタンから取得できます。';
  }
  if(haasSelected&&!d.haas_available){
    $('asrModelInfo').textContent=(dl.active&&dl.target==='haas')?'Haasモデルをダウンロードしています…':'Haasモデルが未配置です。下のボタンからダウンロードできます。';
  }
  const inworldSelected=$('asrNoiseModel').value==='inworld';
  $('downloadInworldBtn').hidden=!(inworldSelected&&!d.noise_reduction_available);
  $('downloadInworldBtn').disabled=locked;
  if(inworldSelected&&!d.noise_reduction_available){
    $('noiseReductionInfo').textContent=(dl.active&&dl.target==='inworld')?'Inworldモデルをダウンロードしています…':'Inworldモデルが未配置です。下のボタンからダウンロードできます。';
  }
  const message=$('modelDownloadStatus');
  message.hidden=!dl.active&&!modelDlPending&&!['done','error'].includes(dl.state);
  message.textContent=dl.active?dl.message:modelDlPending?'ダウンロードを開始しています…':dl.state==='error'?'モデル取得エラー: '+(dl.error||dl.message)+'（ボタンから再試行できます）':dl.state==='done'?dl.message:'';
  updateRecognitionButtons();
  if(dl.active&&!modelDlTimer) modelDlTimer=setInterval(()=>refreshModelHealth().catch(()=>{}),1500);
  if(!dl.active&&modelDlTimer){clearInterval(modelDlTimer);modelDlTimer=null;}
}
async function refreshModelHealth(){
  const ticket=++healthRequest;
  const d=await request(modelHealth());
  if(ticket!==healthRequest)return;
  syncModelButtons(d);
  $('device').textContent=d.model_loaded?'実行環境: '+d.device:'モデル: '+(recognitionBlocked()?'取得が必要、または準備中':'取得済み・認識開始時に読み込み');
  if(!d.clear_available)$('asrNoiseModel').querySelector('option[value="clear"]').disabled=true;
}
async function triggerModelDownload(name){
  if(busy||modelDlPending||latestModelHealth?.model_download?.active)return;
  error('');
  modelDlPending=true;
  if(latestModelHealth)syncModelButtons(latestModelHealth);
  try{
    const dl=await request('/api/models/'+name+'/download',{method:'POST'});
    if(latestModelHealth)syncModelButtons({...latestModelHealth,model_download:dl});
  }catch(e){error(e.message);}
  finally{
    modelDlPending=false;
    if(latestModelHealth)syncModelButtons(latestModelHealth);
    await refreshModelHealth().catch(e=>error(e.message));
  }
}
$('downloadRumbleBtn').onclick=()=>triggerModelDownload('rumble');
$('downloadHaasBtn').onclick=()=>triggerModelDownload('haas');
$('downloadHaasV15Btn').onclick=()=>triggerModelDownload('haas_v15');
async function uploadHaasFocus(){
  if($('asrModel').value!=='haas_v15')return '';
  const file=$('asrFocusFile').files[0];
  if(!file)return '';
  if(file.size>16*1024*1024)throw Error('話者登録用ファイルは16MB以下にしてください');
  const data=new FormData();
  data.append('audio',file,file.name);
  const result=await request('/api/models/haas_v15/focus',{method:'POST',body:data});
  if(typeof result.focus_token!=='string')throw Error('話者登録の結果が不正です');
  return result.focus_token;
}
$('downloadInworldBtn').onclick=()=>triggerModelDownload('inworld');
$('asrModel').addEventListener('change',()=>{
  if(latestModelHealth)syncModelButtons(latestModelHealth);else updateAsrModel();
  refreshModelHealth().catch(e=>error(e.message));
});
$('asrNoiseModel').addEventListener('change',()=>{if(latestModelHealth)syncModelButtons(latestModelHealth);});
$('asrNoiseReduction').addEventListener('change',()=>{if(latestModelHealth)syncModelButtons(latestModelHealth);});
updateAsrModel();
function setBusy(v){busy=v;$('asrModel').disabled=v;$('asrNoiseReduction').disabled=v;$('asrNoiseModel').disabled=v;$('asrClearAgreement').disabled=v;$('cancel').disabled=!v;$('fileInput').disabled=v;$('record').disabled=v||!!recorder;if(latestModelHealth)syncModelButtons(latestModelHealth);else updateAsrModel();updateRecognitionButtons();}
function chooseFile(file){if(!file)return;selectedFile=file;$('fileName').textContent=file.name;updateRecognitionButtons();$('duration').textContent='';error('');}
function tab(which){const mic=which==='mic';$('filePane').hidden=mic;$('micPane').hidden=!mic;$('tabFile').classList.toggle('active',!mic);$('tabMic').classList.toggle('active',mic);$('tabFile').setAttribute('aria-selected',String(!mic));$('tabMic').setAttribute('aria-selected',String(mic));}
$('tabFile').onclick=()=>tab('file');$('tabMic').onclick=()=>tab('mic');
$('fileInput').onchange=e=>chooseFile(e.target.files[0]);
const drop=$('drop');
drop.ondragover=e=>{e.preventDefault();drop.classList.add('drag');};
drop.ondragleave=()=>drop.classList.remove('drag');
drop.ondrop=e=>{e.preventDefault();drop.classList.remove('drag');if(!busy)chooseFile(e.dataTransfer.files[0]);};
$('record').onclick=async()=>{
  error('');
  try{
    micStream=await navigator.mediaDevices.getUserMedia({audio:true});
    const formats=['audio/webm;codecs=opus','audio/webm','audio/mp4'];
    const mime=formats.find(f=>MediaRecorder.isTypeSupported(f))||'';
    recorder=new MediaRecorder(micStream,mime?{mimeType:mime}:undefined);
    parts=[];recorder.ondataavailable=e=>{if(e.data.size)parts.push(e.data);};
    recorder.onstop=()=>{
      const type=recorder.mimeType||'audio/webm';
      const ext=type.includes('mp4')?'m4a':'webm';
      const blob=new Blob(parts,{type});
      chooseFile(new File([blob],`recording-${new Date().toISOString().replace(/[:.]/g,'-')}.${ext}`,{type}));
      if(previewUrl)URL.revokeObjectURL(previewUrl);
      previewUrl=URL.createObjectURL(blob);
      $('preview').src=previewUrl;$('preview').style.display='block';
      micStream.getTracks().forEach(t=>t.stop());
      micStream=null;recorder=null;
      $('record').disabled=false;
      $('recordStatus').textContent='録音完了。文字起こしを開始できます。';
    };
    recorder.start(250);recordingStart=Date.now();
    $('record').disabled=true;$('stop').disabled=false;
    clock=setInterval(()=>{$('recordStatus').textContent=`録音中… ${Math.floor((Date.now()-recordingStart)/1000)}秒`;},300);
  }catch(e){error('マイクを利用できません: '+e.message);}
};
$('stop').onclick=()=>{if(recorder&&recorder.state==='recording'){clearInterval(clock);recorder.stop();$('stop').disabled=true;}};
async function request(path, options){const response=await fetch(path,options);let data;try{data=await response.json();}catch{throw Error('サーバー応答を読み取れません');}if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:`HTTP ${response.status}`);return data;}
async function poll(){
  if(!jobId)return;
  try{
    const info=await request('/api/jobs/'+jobId);
    status(info.message,info.progress);
    if(info.duration!=null)$('duration').textContent=(info.duration/60).toFixed(1)+' 分';
    if(info.text)$('result').value=info.text;
    if(['done','error','cancelled'].includes(info.state)){
      clearInterval(polling);polling=null;setBusy(false);
      if(info.error)error(info.error);
      if(info.state==='cancelled')error('処理を中止しました。');
      $('copy').disabled=!$('result').value;$('download').disabled=!$('result').value;
      jobId=null;
      refreshModelHealth().catch(()=>{});
    }
  }catch(e){clearInterval(polling);polling=null;setBusy(false);error('状態の確認に失敗しました: '+e.message);}
}
$('start').onclick=async()=>{
  if(!selectedFile||busy||recognitionBlocked())return;
  error('');$('result').value='';$('copy').disabled=true;$('download').disabled=true;
  setBusy(true);status('ファイルを送信しています',0);
  try{
    validateClear();
    clearCancelRequested=false;
    const useClear=$('asrNoiseReduction').checked && $('asrNoiseModel').value==='clear';
    let upload=selectedFile;
    if(useClear){
      const m=await import('/static/clear-integration.js');
      upload=await m.enhanceFileWithClear(
        selectedFile, (msg,pct)=>status(msg,pct),
        ()=>clearCancelRequested
      );
    }
    if(clearCancelRequested) throw Error('処理を中止しました');
    const data=new FormData();data.append('audio',upload,upload.name);data.append('language',$('language').value);data.append('model',$('asrModel').value);
    data.append('filler',String($('asrFiller').checked));
    data.append('verbatim',String($('asrVerbatim').checked));
    data.append('digits',String($('asrDigits').checked));
    data.append('final_pass',String($('asrFinalPass').checked));
    data.append('vocabulary',$('asrVocabulary').value);
    data.append('noise_reduction',String($('asrNoiseReduction').checked && $('asrNoiseModel').value==='inworld'));
    const focusToken=await uploadHaasFocus();
    if(focusToken)data.append('focus_token',focusToken);
    const response=await request('/api/transcribe',{method:'POST',body:data});
    jobId=response.job_id;await poll();if(jobId)polling=setInterval(poll,900);
  }catch(e){error(e.message);setBusy(false);status('エラー',0);}
};
$('cancel').onclick=async()=>{if(jobId)try{await request('/api/jobs/'+jobId+'/cancel',{method:'POST'});$('cancel').disabled=true;}catch(e){error(e.message);}else clearCancelRequested=true;};
$('copy').onclick=async()=>{try{await navigator.clipboard.writeText($('result').value);$('copy').textContent='コピーしました';setTimeout(()=>$('copy').textContent='テキストをコピー',1600);}catch(e){error('コピーに失敗しました: '+e.message);}};
$('download').onclick=()=>{
 const blob=new Blob([$('result').value],{type:'text/plain;charset=utf-8'});
 const url=URL.createObjectURL(blob),link=document.createElement('a');
 link.href=url;link.download=(selectedFile?.name||'recording').replace(/\.[^.]+$/,'')+'.txt';
 document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),2000);
};
updateRecognitionButtons();
refreshModelHealth().catch(()=>$('device').textContent='ローカルサーバーに接続できません');
