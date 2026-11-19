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
  let transcriptParts = [];
  let segments = 0;
  let stopAsked = false;
  let finishingUi = false;
  const MAX_SOCKET_BUFFER = 8 * 1024 * 1024;

  function setLiveStatus(value) {
    liveMicStatus.textContent = value;
  }
  function updateControls() {
    const active = state !== 'idle';
    liveStart.disabled = active || busy;
    liveStop.disabled = !['capturing','starting'].includes(state);
    $('start').hidden = mode === 'live';
    $('start').disabled = busy || !selectedFile;
    $('copy').disabled = !$('result').value;
    $('download').disabled = !$('result').value;
  }
  // Keep existing file upload / record-and-transcribe paths intact.
  tab = function(next) {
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

  function renderSegment(info) {
    segments += 1;
    if (info.text) {
      transcriptParts.push(info.text);
      $('result').value = transcriptParts.join('\n');
      $('result').scrollTop = $('result').scrollHeight;
    }
    $('duration').textContent = (info.audio_end_seconds ?? 0).toFixed(1) + ' 秒';
    details.textContent = '確定済み ' + segments + ' 区間 / ' +
      '直近の認識時間 ' + (info.processing_ms / 1000).toFixed(1) + ' 秒 / ' +
      '推論待ち ' + info.remaining + ' 区間';
    $('copy').disabled = !$('result').value;
    $('download').disabled = !$('result').value;
    if (state === 'capturing') {
      status('マイク音声を逐次文字起こし中', 0);
      $('progressValue').textContent = 'LIVE';
      $('bar').style.width = '100%';
    }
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
    state = 'idle';
    finishingUi = false;
    setBusy(false);
    $('language').disabled = false;
    updateControls();
    if (failedMessage) {
      setLiveStatus('停止しました');
      status('認識エラー', 0);
      error(failedMessage);
    } else {
      setLiveStatus('ライブ認識が終了しました');
      status('文字起こし完了', 100);
    }
    fetch('/api/health').then(response => response.json())
      .then(data => { if (data.model_loaded) $('device').textContent = '実行環境: ' + data.device; })
      .catch(() => {});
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
      case 'segment':
        renderSegment(msg);
        break;
      case 'lag':
        details.textContent = msg.message + '（' + msg.queued + ' 区間待ち）';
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
    if (state !== 'idle' || busy) return;
    state = 'starting';
    stopAsked = false;
    transcriptParts = [];
    segments = 0;
    $('result').value = '';
    $('duration').textContent = '';
    error('');
    setBusy(true);
    updateControls();
    setLiveStatus('マイクへのアクセスを確認しています');
    status('マイクの準備中', 0);
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error('この環境はマイク入力に対応していません。');
      if (!window.AudioWorkletNode || !window.WebSocket) throw new Error('AudioWorklet / WebSocket が利用できません。');
      media = await navigator.mediaDevices.getUserMedia({
        audio: {channelCount:1, echoCancellation:true, noiseSuppression:true, autoGainControl:true}
      });
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      audioContext = new AudioContextClass({sampleRate:16000});
      if (!audioContext.audioWorklet) throw new Error('音声処理機能が無効です。');
      await audioContext.audioWorklet.addModule('/static/mic-worklet.js');
      worklet = new AudioWorkletNode(audioContext, 'rumble-mic-pcm', {
        numberOfInputs:1, numberOfOutputs:1, outputChannelCount:[1]
      });
      worklet.port.onmessage = event => {
        if (event.data instanceof Float32Array) sendAudio(event.data.buffer);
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
            type:'start', language:$('language').value,
            sample_rate:audioContext.sampleRate
          }));
          audioSource.connect(worklet);
          // The silent output keeps the worklet processing without feedback.
          worklet.connect(audioContext.destination);
          await audioContext.resume();
          if (audioContext.state !== 'running') throw new Error('マイク音声の処理を開始できません。');
          state = 'capturing';
          startedAt = Date.now();
          setLiveStatus('マイク録音中・認識結果を待っています');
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
