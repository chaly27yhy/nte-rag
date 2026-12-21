'use strict';

/* ------------------------------------------------------------------ */
/* 问答                                                                */
/* ------------------------------------------------------------------ */

/** 聊天记录里保留的最大气泡数：超过就从头丢掉。 */
const MAX_BUBBLES = 200;

function appendBubble(role, html, extraClass) {
  const box = document.createElement('div');
  box.className = 'bubble ' + role + (extraClass ? ' ' + extraClass : '');
  box.innerHTML = '<div class="bubble-body">' + html + '</div>';
  const log = $('chat-log');
  const host = $('chat-thread') || log;
  host.appendChild(box);
  // 长会话下 DOM 只增不减：多问几十轮之后滚动与重排会越来越卡。保留最近 200 条即可。
  while (log.querySelectorAll('.bubble').length > MAX_BUBBLES) log.querySelector('.bubble').remove();
  log.scrollTop = log.scrollHeight;
  return box;
}

function collapseLaunchForChat() {
  const launch = $('launch');
  if (launch) launch.hidden = true;
  const bar = $('launch-bar');
  if (bar) bar.hidden = false;
  const toggle = $('launch-toggle');
  if (toggle) {
    toggle.textContent = '展开首页看板';
    toggle.setAttribute('aria-expanded', 'false');
  }
  const fresh = $('new-chat');
  if (fresh) fresh.hidden = false;
}

/**
 * 流式渲染节流：每个动画帧最多把累积的 markdown 重渲染一次。
 * 原来每来一个 token 就整体重渲染再滚到底，长回答时主线程被几千次 innerHTML
 * 解析占满，输入与滚动都会卡。定时器是兜底：标签页切到后台时 requestAnimationFrame
 * 不回调，没有它最后一段文字要等回到前台才出现。
 */
function makeStreamPainter(body, prefix = () => '') {
  let text = '';
  let ticking = false;
  let timer = null;
  let stopped = false;
  const paint = () => {
    ticking = false;
    if (timer) { clearTimeout(timer); timer = null; }
    if (stopped) return;
    body.innerHTML = prefix() + renderMarkdown(text) + '<span class="typing"></span>';
    $('chat-log').scrollTop = $('chat-log').scrollHeight;
  };
  const schedule = () => {
    if (ticking) return;
    ticking = true;
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(paint);
    else timer = setTimeout(paint, 50);
  };
  return {
    push(chunk) { text += chunk; schedule(); },
    /* 收尾前必须先 flush：否则已经排队但还没执行的那一帧会在
       「最终结果 / 错误提示」写完之后把它覆盖掉。 */
    flush() { stopped = true; if (timer) { clearTimeout(timer); timer = null; } return text; },
    get text() { return text; }
  };
}

/** 来源只显示「域名 + 末段路径」，完整网址在 title 与链接里，避免一行被长 URL 占满 */
function shortUrl(url) {
  const text = String(url || '');
  try {
    const parsed = new URL(text);
    const parts = parsed.pathname.split('/').filter(Boolean);
    const tail = parts.length ? '/' + parts[parts.length - 1] : '';
    return parsed.hostname.replace(/^www\./, '') + tail.slice(0, 40);
  } catch (error) {
    return text.slice(0, 60);
  }
}

function renderSources(citations, webUsed, warnings, candidateOnly = false, includeExcerpts = false) {
  const warnBlock = (list) => {
    if (!list || !list.length) return '';
    return '<div class="cite-group"><div class="cite-group-title">' + icon('i-warn') + '资料提示</div>'
      + list.map((w) => '<div class="source-item">· ' + esc(w) + '</div>').join('') + '</div>';
  };
  if (!citations || !citations.length) {
    return warnBlock(warnings) ? '<div class="sources">' + warnBlock(warnings) + '</div>' : '';
  }
  let html = '<div class="sources">';
  const groups = new Map();
  citations.forEach((item) => {
    const key = item.url || ('local:' + item.index);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  });
  html += '<details class="references"><summary>' + icon('i-book')
    + (candidateOnly ? '候选资料（回答未提供有效引用）' : '查看依据')
    + ' · ' + groups.size + ' 份 · ' + (webUsed ? '含本次联网抓取' : '本地资料') + '</summary>';
  groups.forEach((group) => {
    const item = group[0];
    const primary = safeHref(item.url);
    const links = Array.from(new Set(group.flatMap((r) => r.supporting_urls || [])));
    const title = item.title || '未命名';
    const meta = [item.basis, item.published_at ? '发布于 ' + item.published_at : '',
      item.version ? '版本 ' + item.version : '', item.summary_origin === 'ai' ? 'AI 摘要' : '',
      item.schedule_note].filter(Boolean);
    html += '<div class="cite-card" data-cite-indices=",' + group.map((r) => esc(r.index)).join(',') + ',">'
      + (candidateOnly ? '' : '<span class="idx">' +
      group.map((r) => '[' + esc(r.index) + ']').join(' ') + '</span>') +
      '<div class="cite-body"><div class="cite-title">' + esc(title) + sourceTag(item.source_type) + '</div>' +
      '<div class="cite-meta">' + esc(meta.join(' · ')) + '</div>' +
      (includeExcerpts ? group.filter(r => r.preview).map(r => '<p class="cite-excerpt">'
        + esc(r.preview) + '</p>').join('') : '') +
      (primary ? linkOrText(primary, icon('i-link') + esc(shortUrl(primary)), primary) : '') +
      links.map((link) => linkOrText(link, '交叉依据 · ' + esc(shortUrl(link)))).join(' ') +
      (group.length > 1 ? '<div class="muted small">' + Array.from(new Set(group.slice(1).map(r => r.title)))
        .filter(value => value !== title).map(esc).join(' · ') + '</div>' : '') +
      '</div></div>';
  });
  html += '</details>';
  return html + warnBlock(warnings) + '</div>';
}

function chatContext(allowModel) {
  // 模型重开后，从最近一段允许使用模型的对话开始。离线轮次仍可供本机解析追问。
  const history = CHAT_HISTORY.slice(-6);
  let start = 0;
  if (allowModel) history.forEach((turn, i) => { if (turn.noModel) start = i + 1; });
  return history.slice(start).map(({role, content, version_context}) =>
    version_context ? {role, content, version_context} : {role, content});
}

async function sendQuestion() {
  // 并发保护：正在流式回答时不再发起新一轮。否则第二次提问会覆盖 CHAT_ABORT，
  // 第一条请求的 signal 变成孤儿、「停止生成」也停不掉它，而且先跑完的那一轮
  // 会把按钮和控制权恢复，留下一条停不下来的幽灵流。
  if (CHAT_ABORT) return;
  const question = $('question').value.trim();
  if (!question) return;
  if (question.length > 4000) {
    toast('问题太长了（上限 4000 字），请精简后重试', 'error');
    return;
  }
  const web = $('allow-web');
  const allowWeb = web.checked;
  const allowModel = !!APP_STATE?.llm_ready && $('allow-model').checked;
  web.checked = CHAT_WEB_DEFAULT;
  $('question').value = '';
  autoGrowQuestion();
  collapseLaunchForChat();
  appendBubble('user', '<p>' + esc(question) + '</p>');

  const bubble = appendBubble('assistant', '<p class="muted">正在准备…</p>');
  const body = bubble.querySelector('.bubble-body');
  let review = null;
  const answer = makeStreamPainter(body, () => noticeMessage(review));
  const userTurn = { role: 'user', content: question, noModel: !allowModel };
  let terminal = false;
  let citations = [];
  let webUsed = false;
  let warnings = [];

  // 用局部 controller 而不是每处都读全局：finally 里据此判断「我还是当前这一轮吗」，
  // 避免已经过期的回调把新的一轮的状态清掉。
  const controller = new AbortController();
  CHAT_ABORT = controller;

  setButton($('send-btn'), '发送', 'i-send', true);
  $('stop-btn').classList.remove('hidden');

  try {
    const response = await fetch('/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        question: question,
        history: chatContext(allowModel),
        allow_model: allowModel,
        allow_web: allowWeb
      }),
      signal: controller.signal
    });
    if (!response.ok) {
      const raw = await response.text();
      // 服务端的错误体通常是 JSON（{"detail": "..."}）。直接把它当文案用，
      // 「查看原始错误」里就会显示整坨 JSON；这里先尝试解析出 detail。
      let detail = raw;
      try {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed.detail === 'string') detail = parsed.detail;
      } catch (error) { /* 不是 JSON 就原样用 */ }
      const failure = new Error(detail || response.statusText);
      failure.status = response.status;
      throw failure;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let statusLines = [];

    const handleEvent = (event) => {
      if (terminal) return;
      if (event.type === 'status') {
        statusLines.push(event.message);
        setPhase(statusLines[statusLines.length - 1]);
        body.innerHTML = '<p class="muted">' + esc(statusLines[statusLines.length - 1]) + '</p>';
      } else if (event.type === 'sources') {
        if (event.version_context && event.version_context !== question) {
          userTurn.version_context = event.version_context;
        }
        citations = event.citations || [];
        webUsed = !!event.web_used;
        warnings = event.warnings || [];
        review = event.notice_freshness;
      } else if (event.type === 'token') {
        hidePhase();
        answer.push(event.text || '');
      } else if (event.type === 'done') {
        const answerText = answer.flush();
        if (Array.isArray(event.citations)) citations = event.citations;
        const candidates = event.candidate_sources || [];
        const meta = [];
        if (event.latency_ms >= 100) meta.push((event.latency_ms / 1000).toFixed(1) + ' 秒');
        if (event.retrieval) {
          const context = event.retrieval.version_context;
          if (context && context !== question) userTurn.version_context = context;
          meta.push('本地命中 ' + (event.retrieval.facts + event.retrieval.chunks) + ' 条');
          if (event.retrieval.web_attempted) meta.push('联网抓取 ' + event.retrieval.web_pages + ' 页');
        }
        if (Array.isArray(event.warnings)) warnings = event.warnings;
        review = event.retrieval?.notice_freshness || review;
        warnings = warnings.filter(w => w !== review?.message && !answerText.startsWith(w));
        if (event.degraded) meta.push('本次未使用 AI 总结');
        else if (event.retrieval?.context_reduced) meta.push('已精简本机模型的输入');
        body.innerHTML = noticeMessage(review) + presentAnswer(answerText, event, citations, question)
          + '<div class="meta-line">' + meta.map((m) => '<span>' + esc(m) + '</span>').join('')
          + (answerText ? '<button type="button" class="ghost cite-copy" data-copy-answer="1">'
            + icon('i-copy') + '复制回答</button>' : '')
          + '</div>'
          + renderSources(citations.length ? citations : candidates, webUsed, warnings,
            !citations.length && candidates.length > 0, event.retrieval?.direct_answer || event.retrieval?.notice_list);
        bubble.dataset.raw = (review?.stale ? review.message + '\n\n' : '') + answerText;
        // 长答案完成后优先展示结论，用户已经滚到之前的消息时不强制跳转。
        if ($('chat-log').scrollHeight - $('chat-log').clientHeight - $('chat-log').scrollTop < bubble.offsetHeight + 50) {
          bubble.scrollIntoView({block: 'nearest'});
        }
        // 只有服务端确认完成，才把可见的这一轮交给下一次请求。
        if (answerText) {
          CHAT_HISTORY.push(userTurn, { role: 'assistant', content: answerText, noModel: !allowModel });
          CHAT_HISTORY = CHAT_HISTORY.slice(-12);
        }
        terminal = true;
      } else if (event.type === 'error') {
        // 流内错误（模型调用失败等）：先停掉节流绘制，
        // 否则排队中的那一帧会在错误提示之后执行，把提示盖回半截回答。
        answer.flush();
        bubble.classList.add('error');
        hidePhase();
        body.innerHTML = humanizeError(event.message);
        terminal = true;
      }
    };

    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      let index;
      while ((index = buffer.indexOf('\n\n')) >= 0) {
        const raw = buffer.slice(0, index);
        buffer = buffer.slice(index + 2);
        const line = raw.split('\n').find((l) => l.startsWith('data:'));
        if (!line) continue;
        let event = null;
        try { event = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
        if (event.type === 'end') continue;
        handleEvent(event);
      }
    }

    if (!terminal && !controller.signal.aborted) throw new Error('回答中途断开，请重新提问。');
    if (!terminal) throw new DOMException('已停止生成', 'AbortError');
  } catch (error) {
    if (terminal) return;
    // 先落定已经收到的文字：不 flush 的话，排队中的那一帧会在错误提示之后
    // 再执行一次，把「请求失败」盖回成半截回答。
    const partial = answer.flush();
    if (controller.signal.aborted) {
      body.innerHTML = noticeMessage(review) + renderMarkdown(partial)
        + '<p class="muted small">已停止生成；上面是已经写出的部分。</p>';
      // 中止时也要写入历史：否则下一轮带上的 history 与用户屏幕上看到的内容
      // 不一致，模型会以为对话里没有这一轮。
      CHAT_HISTORY.push(userTurn);
      CHAT_HISTORY.push({ role: 'assistant', content: partial || '（已停止生成）', noModel: !allowModel });
      if (CHAT_HISTORY.length > 12) CHAT_HISTORY = CHAT_HISTORY.slice(-12);
    } else {
      bubble.classList.add('error');
      body.innerHTML = humanizeError(error);
    }
  } finally {
    // 只有「当前这一轮」才能收尾：并发被拦住后这里是双保险，
    // 防止未来改动引入第二轮时把状态清错。
    if (CHAT_ABORT === controller) {
      CHAT_ABORT = null;
      hidePhase();
      $('stop-btn').classList.add('hidden');
      setButton($('send-btn'), '发送', 'i-send', false);
      loadState().catch(() => {});
    }
  }
}

/** 阶段提示：把「正在检索 / 正在联网 / 正在总结」显性化，避免看起来像卡死 */
function setPhase(text) {
  if (!text) return;
  $('chat-phase-text').textContent = text;
  $('chat-phase').classList.remove('hidden');
}

function hidePhase() {
  $('chat-phase').classList.add('hidden');
}
