/* Windows native WebView2 low-latency microphone transcription UI. */
(() => {
  'use strict';
  const oldTab = tab;
  const liveTab = $('tabLive');
  const livePane = $('livePane');
  const liveStart = $('liveStart');
  const liveStop = $('liveStop');
  const liveMicStatus = $('liveMicStatus');
  const details = $('liveDetails');
  let mode = 'file';
  let state = 'idle';
  let socket = null;
  let media = null;
  let audioContext = null;
  let audioSource = null;
  let worklet = null;
  let startedAt = 0;
  let liveTimer = null;
  let committedParts = [];
  let provisionalText = '';
  let segments = 0;
  let revisions = 0;
  let stopAsked = false;
  let finishingUi = false;
  let clearStream = null;
  let clearModule = null;
  let useClear = false;
  const MAX_SOCKET_BUFFER = 8 * 1024 * 1024;

  function setLiveStatus(value) {
    liveMicStatus.textContent = value;
  }
  function updateControls() {
    const active = state !== 'idle';
    liveStart.disabled = active || busy || recognitionBlocked();
    liveStop.disabled = !['capturing','starting'].includes(state);
    $('asrNoiseReduction').disabled = latestModelHealth?.profile === 'haas-onnx' || active || busy;
    $('start').hidden = mode === 'live';
    $('start').disabled = busy || !selectedFile || recognitionBlocked();
    $('copy').disabled = !$('result').value;
    $('download').disabled = !$('result').value;
  }
  // Keep existing file upload / record-and-transcribe paths intact.
  tab = function(next) {
    if (next === 'live' && latestModelHealth?.profile === 'haas-onnx') return;
    if (state !== 'idle' || busy) {
      error('実行中の処理を終了してから入力方法を切り替えてください。');
      return;
    }
    mode = next;
    oldTab(next === 'mic' ? 'mic' : 'file');
    livePane.hidden = next !== 'live';
    $('filePane').hidden = next !== 'file';
    $('micPane').hidden = next !== 'mic';
    liveTab.classList.toggle('active', next === 'live');
    liveTab.setAttribute('aria-selected', String(next === 'live'));
    $('liveTranscriptState').hidden = next !== 'live';
    if (next === 'live') {
      $('tabFile').classList.remove('active');
      $('tabFile').setAttribute('aria-selected','false');
      $('tabMic').classList.remove('active');
      $('tabMic').setAttribute('aria-selected','false');
    }
    error('');
    updateControls();
  };
  liveTab.onclick = () => tab('live');

  function renderTranscript() {
    // Only the current rolling window is mutable. Older committed windows
    // are appended exactly once and never re-used in subsequent inference.
    const combined = [...committedParts, provisionalText].filter(Boolean).join('\n');
    const result = $('result');
    const nearBottom = result.scrollHeight - result.scrollTop - result.clientHeight < 65;
    result.value = combined;
    if (nearBottom) result.scrollTop = result.scrollHeight;
    $('liveCommittedLabel').textContent = '確定済み ' + committedParts.length + ' 区間';
    $('liveDraftLabel').textContent = provisionalText ? '暫定・後続音声で修正されます' : '暫定結果なし';
    $('liveDraftPreview').textContent = provisionalText || '次の発話を待っています';
    $('copy').disabled = !combined;
    $('download').disabled = !combined;
  }

  function renderPartial(info) {
    if (info.pass !== 'final_pass') segments += 1;
    revisions += info.revised ? 1 : 0;
    provisionalText = info.text || '';
    renderTranscript();
    $('liveAgreementLabel').textContent = info.agreement_prefix ?
      '2回の認識で一致した文頭（まだ確定ではありません）：' + info.agreement_prefix :
      '安定した文頭の判定を待っています';
    $('duration').textContent = (info.audio_end_seconds ?? 0).toFixed(1) + ' 秒';
    details.textContent = '認識済み ' + segments + ' 区間 / ' +
      '再認識 ' + revisions + ' 回 / ' +
      '直近 ' + (info.processing_ms / 1000).toFixed(1) + ' 秒 / ' +
      '推論待ち ' + info.remaining + ' 区間';
    if (state === 'capturing') {
      status(info.revised ? '前の発話を含めて暫定結果を修正しました' :
        '暫定結果を表示中（後から修正されます）', 0);
      $('progressValue').textContent = 'LIVE';
      $('bar').style.width = '100%';
    }
  }

  function renderCommit(info) {
    if (info.text) committedParts.push(info.text);
    provisionalText = '';
    renderTranscript();
    $('liveAgreementLabel').textContent = '確定済み';
  }

  async function stopAudio() {
    if (liveTimer) clearInterval(liveTimer);
    liveTimer = null;
    if (audioSource) {
      try { audioSource.disconnect(); } catch (_) {}
      audioSource = null;
    }
    if (worklet) {
      try { worklet.port.postMessage({type: 'flush'}); } catch (_) {}
    }
    // Allow the worklet's final partial PCM frame to be posted before stop.
    await new Promise(resolve => setTimeout(resolve, 120));
    if (media) {
      media.getTracks().forEach(track => track.stop());
      media = null;
    }
    if (worklet) {
      try { worklet.disconnect(); } catch (_) {}
      worklet.port.onmessage = null;
      worklet = null;
    }
    if (audioContext) {
      try { await audioContext.close(); } catch (_) {}
      audioContext = null;
    }
  }

  async function finishLive(failedMessage = null) {
    if (finishingUi) return;
    finishingUi = true;
    await stopAudio();
    stopAsked = false;
    if (socket) {
      try { socket.close(); } catch (_) {}
      socket = null;
    }
    clearStream = null;
    clearModule = null;
    useClear = false;
    state = 'idle';
    finishingUi = false;
    setBusy(false);
    updateControls();
    if (failedMessage) {
      setLiveStatus('停止しました');
      status('認識エラー', 0);
      error(failedMessage);
    } else {
      setLiveStatus('ライブ認識が終了しました');
      status('文字起こし完了', 100);
    }
    refreshModelHealth().catch(() => {});
  }

  function socketMessage(event) {
    let msg;
    try { msg = JSON.parse(event.data); }
    catch { return; }
    if (state === 'idle') return;
    switch (msg.type) {
      case 'loading':
        setLiveStatus('録音中・モデル準備中');
        status('モデルの読み込み中（録音は継続）', 0);
        $('progressValue').textContent = 'LIVE';
        break;
      case 'ready':
        setLiveStatus('録音・認識中');
        status('マイク音声を逐次解析しています', 0);
        $('progressValue').textContent = 'LIVE';
        break;
      case 'partial':
        renderPartial(msg);
        break;
      case 'commit':
        renderCommit(msg);
        break;
      case 'lag':
        details.textContent = msg.message + '（' + msg.queued + ' 区間待ち）';
        break;
      case 'notice':
        details.textContent = msg.message;
        break;
      case 'finalizing':
        setLiveStatus('最後の音声を認識しています');
        status('残りの音声を処理中', 85);
        break;
      case 'finished':
        finishLive();
        break;
      case 'error':
        finishLive(msg.message || '音声の認識に失敗しました。');
        break;
    }
  }

  async function requestStop() {
    if (stopAsked || state === 'idle') return;
    stopAsked = true;
    state = 'stopping';
    liveStop.disabled = true;
    setLiveStatus('録音を停止し、残りの音声を処理しています');
    await stopAudio();
    if (clearStream) {
      try {
        setLiveStatus('Clearの残りの音声を処理しています');
        await clearStream.finish();
      } catch (exc) {
        await finishLive('Clearのライブ処理に失敗しました: ' + exc.message);
        return;
      }
    }
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({type:'stop'}));
    } else {
      finishLive('接続が切れたため、最後の音声を確定できませんでした。');
    }
  }

  function sendAudio(buffer) {
    if (!['capturing','stopping'].includes(state) || !socket || socket.readyState !== WebSocket.OPEN || stopAsked && state !== 'stopping') return;
    if (socket.bufferedAmount > MAX_SOCKET_BUFFER) {
      // Never silently drop audio: stop explicitly and keep committed text.
      error('PCの処理が追いつかないため録音を停止します。確定済みテキストは保持されます。');
      requestStop();
      return;
    }
    socket.send(buffer);
  }

  async function beginLive() {
    if (latestModelHealth?.profile === 'haas-onnx' || state !== 'idle' || busy || recognitionBlocked()) return;
    state = 'starting';
    stopAsked = false;
    committedParts = [];
    provisionalText = '';
    segments = 0;
    revisions = 0;
    renderTranscript();
    $('liveAgreementLabel').textContent = '安定した文頭の判定を待っています';
    $('result').value = '';
    resultSource = null;
    resultLabel();
    $('duration').textContent = '';
    error('');
    setBusy(true);
    updateControls();
    setLiveStatus('マイクへのアクセスを確認しています');
    status('マイクの準備中', 0);
    try {
      validateClear();
      if($('asrModel').value==='haas_v15' && $('asrFocusFile').files.length &&
         $('asrNoiseReduction').checked && $('asrNoiseModel').value==='inworld')
        throw Error('ライブのFocusモードとInworldノイズ除去は同時に使用できません');
      const focusToken=await uploadHaasFocus();
      useClear=$('asrNoiseReduction').checked && $('asrNoiseModel').value==='clear';
      if (useClear) {
        setLiveStatus('Clearモデルを読み込んでいます（初回は時間がかかります）');
        const integrator=await import('/static/clear-integration.js');
        clearModule=await integrator.initializeClear();
        clearStream=integrator.createClearLiveStream(
          clearModule,
          buffer=>sendAudio(buffer),
          exc=>{error('Clearの処理が追いつきません: '+exc.message);requestStop();}
        );
      }
      if (!navigator.mediaDevices?.getUserMedia) throw new Error('この環境はマイク入力に対応していません。');
      if (!window.AudioWorkletNode || !window.WebSocket) throw new Error('AudioWorklet / WebSocket が利用できません。');
      const isolate = $('asrNoiseReduction').checked && $('asrNoiseModel').value==='inworld';
      media = await navigator.mediaDevices.getUserMedia({
        audio: {channelCount:1, echoCancellation:true,
                noiseSuppression:!isolate, autoGainControl:!isolate}
      });
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      audioContext = new AudioContextClass({sampleRate:(isolate || useClear) ? 48000 : 16000});
      if ((isolate || useClear) && audioContext.sampleRate !== 48000)
        throw new Error('ノイズ除去には48kHzのマイク入力が必要です');
      if (!audioContext.audioWorklet) throw new Error('音声処理機能が無効です。');
      await audioContext.audioWorklet.addModule('/static/mic-worklet.js');
      worklet = new AudioWorkletNode(audioContext, 'rumble-mic-pcm', {
        numberOfInputs:1, numberOfOutputs:1, outputChannelCount:[1]
      });
      worklet.port.onmessage = event => {
        if (event.data instanceof Float32Array) {
          if (useClear && clearStream) clearStream.push(event.data);
          else sendAudio(event.data.buffer);
        }
      };
      audioSource = audioContext.createMediaStreamSource(media);
      const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
      socket = new WebSocket(scheme + '//' + location.host + '/api/live');
      socket.binaryType = 'arraybuffer';
      socket.onmessage = socketMessage;
      socket.onclose = () => {
        if (state !== 'idle' && !finishingUi) finishLive('マイク認識の接続が終了しました。');
      };
      socket.onerror = () => {
        if (state !== 'idle') error('認識サーバーへの接続で問題が発生しました。');
      };
      socket.onopen = async () => {
        if (state !== 'starting') return;
        try {
          socket.send(JSON.stringify({
            type:'start', language:$('language').value, model:$('asrModel').value,
            sample_rate:useClear ? 16000 : audioContext.sampleRate,
            filler:$('asrFiller').checked, verbatim:$('asrVerbatim').checked,
            digits:$('asrDigits').checked, final_pass:$('asrFinalPass').checked,
            vocabulary:$('asrVocabulary').value,
            noise_reduction:isolate,focus_token:focusToken
          }));
          audioSource.connect(worklet);
          // The silent output keeps the worklet processing without feedback.
          worklet.connect(audioContext.destination);
          await audioContext.resume();
          if (audioContext.state !== 'running') throw new Error('マイク音声の処理を開始できません。');
          state = 'capturing';
          startedAt = Date.now();
          setLiveStatus((isolate || useClear) ? 'マイク録音中・ノイズ除去を使用しています' : 'マイク録音中・認識結果を待っています');
          liveStop.disabled = false;
          liveTimer = setInterval(() => {
            if (state === 'capturing') {
              const seconds = (Date.now() - startedAt) / 1000;
              $('duration').textContent = seconds.toFixed(1) + ' 秒（録音中）';
            }
          }, 350);
        } catch (e) { finishLive(e.message); }
      };
    } catch (e) {
      finishLive('マイクを開始できませんでした: ' + e.message +
        '。Windowsの「設定 → プライバシーとセキュリティ → マイク」を確認してください。');
    }
  }

  liveStart.onclick = beginLive;
  liveStop.onclick = requestStop;
  window.addEventListener('beforeunload', () => {
    if (socket && socket.readyState === WebSocket.OPEN)
      try { socket.send(JSON.stringify({type:'cancel'})); } catch (_) {}
    if (media) media.getTracks().forEach(track => track.stop());
  });
  updateControls();
})();
