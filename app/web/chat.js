'use strict';

/* ------------------------------------------------------------------ */
/* 问答                                                                */
/* ------------------------------------------------------------------ */

/** 聊天记录里保留的最大气泡数：超过就从头丢掉。 */
const MAX_BUBBLES = 200;
let CHAT_SESSION_ID = '';
let CHAT_RECORDS = [];
let CHAT_SESSIONS = [];
// 会话内容、历史列表分别防乱序。写入按会话排队，删除必须等在途保存完成。
let chatSaveSeq = 0;
let chatListSeq = 0;
let lastChatSave = null;
const pendingChatSaves = new Set();
let deletingHistory = false;

function renderAssistantBubble(bubble, rec) {
  const body = bubble.querySelector('.bubble-body');
  const citations = Array.isArray(rec.citations)
    ? rec.citations.filter(item => Number.isInteger(item?.index) && item.index > 0) : [];
  const candidates = Array.isArray(rec.candidate_sources) ? rec.candidate_sources : [];
  const review = rec.notice_freshness || rec.retrieval?.notice_freshness || null;
  const answerText = rec.content || '';
  const meta = Array.isArray(rec.meta) ? rec.meta : [];
  const warnings = Array.isArray(rec.warnings) ? rec.warnings : [];
  const includeExcerpts = !!(rec.retrieval?.direct_answer || rec.retrieval?.notice_list);
  body.innerHTML = noticeMessage(review)
    + (rec.stopped
      ? renderMarkdown(answerText, citations) + '<p class="muted small">已停止生成；上面是已经写出的部分。</p>'
        + renderSources(citations, !!rec.web_used, [])
      : presentAnswer(answerText, { degraded: !!rec.degraded, retrieval: rec.retrieval || {} }, citations, rec.question || ''))
    + (!rec.stopped ? '<div class="meta-line">' + meta.map((m) => '<span>' + esc(m) + '</span>').join('')
      + (answerText ? '<button type="button" class="ghost cite-copy" data-copy-answer="1">'
        + icon('i-copy') + '复制回答</button>' : '')
      + '</div>'
      + renderSources(citations.length ? citations : candidates, !!rec.web_used, warnings,
        !citations.length && candidates.length > 0, includeExcerpts) : '');
  bubble.dataset.raw = rec.raw !== undefined ? rec.raw
    : (review?.stale ? review.message + '\n\n' : '') + answerText;
}

function renderChatSessionList() {
  const recentBox = $('recent-chats');
  const histBtn = $('chat-history-btn');
  if (histBtn) histBtn.hidden = !CHAT_SESSIONS.length;
  if (recentBox) {
    if (!CHAT_SESSIONS.length) {
      recentBox.hidden = true;
      recentBox.innerHTML = '';
    } else {
      recentBox.hidden = false;
      recentBox.innerHTML = '<span class="recent-title">最近对话</span><div class="chips">'
        + CHAT_SESSIONS.slice(0, 3).map((item) =>
          '<button type="button" class="chip" data-restore-session="' + esc(item.id) + '" title="'
          + esc(item.title) + '">' + esc(item.title) + '</button>').join('')
        + '</div><button type="button" class="ghost small" data-open-history="1">全部 '
        + CHAT_SESSIONS.length + '</button>';
    }
  }
  const list = $('history-list');
  if (list) {
    if (!CHAT_SESSIONS.length) {
      list.innerHTML = emptyState('i-clock', '还没有对话记录', '提问后会自动保存在本机，不随资料导出包或快照分享。');
    } else {
      list.innerHTML = CHAT_SESSIONS.map((item) =>
        '<div class="history-session-row">'
        + '<button type="button" class="history-session-open" data-restore-session="' + esc(item.id) + '">'
        + '<strong>' + esc(item.title) + '</strong>'
        + '<small class="muted">' + esc(fmtTime(item.updated_at)) + ' · ' + Number(item.count || 0) + ' 条消息</small>'
        + '</button>'
        + '<button type="button" class="ghost danger" data-delete-session="' + esc(item.id)
        + '" aria-label="删除对话 ' + esc(item.title) + '">删除</button>'
        + '</div>').join('');
    }
  }
  const clearBtn = $('history-clear');
  if (clearBtn) clearBtn.disabled = !CHAT_SESSIONS.length;
}

async function loadChatSessions() {
  const seq = ++chatListSeq;
  try {
    const data = await api('/api/chat/sessions');
    if (seq !== chatListSeq) return;
    CHAT_SESSIONS = Array.isArray(data?.items) ? data.items : [];
    renderChatSessionList();
  } catch (error) {
    if (seq === chatListSeq) toast('读取对话历史失败：' + describeError(error), 'error');
  }
}

async function saveCurrentSession() {
  if (!CHAT_RECORDS.length) return;
  const seq = ++chatSaveSeq;
  ++chatListSeq;
  const payload = { messages: CHAT_RECORDS.slice(-60) };
  const id = CHAT_SESSION_ID;
  const previous = lastChatSave;
  const write = (async () => {
    // 首轮还没拿到编号时，下一轮沿用它的返回值，避免同一段对话存成两个会话。
    const prior = previous ? await previous.catch(() => null) : null;
    if (id || prior?.session?.id) payload.id = id || prior.session.id;
    return api('/api/chat/sessions', { method: 'POST', body: payload });
  })();
  lastChatSave = write;
  pendingChatSaves.add(write);
  try {
    const res = await write;
    if (seq === chatSaveSeq && res?.session?.id) {
      CHAT_SESSION_ID = res.session.id;
      ++chatListSeq;
      CHAT_SESSIONS = [res.session, ...CHAT_SESSIONS.filter((item) => item.id !== res.session.id)].slice(0, 30);
      renderChatSessionList();
    }
  } catch (error) {
    if (seq === chatSaveSeq) toast('本轮对话仅保留在当前窗口：' + describeError(error), 'error');
  } finally {
    pendingChatSaves.delete(write);
    if (lastChatSave === write) lastChatSave = null;
  }
}

function resetChatSession() {
  ++chatSaveSeq;
  lastChatSave = null;
  if (CHAT_ABORT) {
    CHAT_ABORT.abort();
    CHAT_ABORT = null;
    hidePhase();
    $('stop-btn').classList.add('hidden');
    setButton($('send-btn'), '发送', 'i-send', false);
  }
  CHAT_SESSION_ID = '';
  CHAT_RECORDS = [];
  CHAT_HISTORY = [];
  const log = $('chat-log');
  if (log) {
    log.querySelectorAll('.bubble').forEach((el) => el.remove());
    log.scrollTop = 0;
    log.removeAttribute('aria-busy');
    $('chat-latest').hidden = true;
  }
  const launch = $('launch');
  if (launch) launch.hidden = false;
  if ($('launch-bar')) $('launch-bar').hidden = true;
  if ($('launch-toggle')) {
    $('launch-toggle').textContent = '展开首页看板';
    $('launch-toggle').setAttribute('aria-expanded', 'false');
  }
  if ($('new-chat')) $('new-chat').hidden = true;
  const q = $('question');
  if (q) {
    q.value = '';
    if (typeof autoGrowQuestion === 'function') autoGrowQuestion();
    q.focus();
  }
  if (typeof renderStarterAsks === 'function') renderStarterAsks();
  if (typeof loadPlayer === 'function') loadPlayer();
}

async function restoreChatSession(id) {
  if (CHAT_ABORT) { toast('请先停止或等待本次回答完成'); return; }
  if (deletingHistory) return;
  const seq = ++chatSaveSeq;
  try {
    if (lastChatSave) await lastChatSave.catch(() => null);
    if (seq !== chatSaveSeq || deletingHistory) return;
    const session = await api('/api/chat/sessions/' + encodeURIComponent(id));
    if (seq !== chatSaveSeq || CHAT_ABORT || session?.id !== id || !Array.isArray(session.messages)) return;
    lastChatSave = null;
    CHAT_SESSION_ID = session.id;
    CHAT_RECORDS = session.messages.slice(-60);
    CHAT_HISTORY = CHAT_RECORDS
      .filter((m) => m.role === 'user' || m.role === 'assistant')
      .map(({ role, content, version_context, noModel }) => {
        const turn = { role, content: content || '（已停止生成）', noModel: !!noModel };
        if (version_context) turn.version_context = version_context;
        return turn;
      }).slice(-12);
    const log = $('chat-log');
    log.querySelectorAll('.bubble').forEach((el) => el.remove());
    CHAT_RECORDS.forEach((rec) => {
      if (rec.role === 'user') {
        appendBubble('user', '<p>' + esc(rec.content) + '</p>');
      } else {
        const bubble = appendBubble('assistant', '');
        renderAssistantBubble(bubble, rec);
      }
    });
    collapseLaunchForChat();
    const dialog = $('history-dialog');
    if (dialog?.open) dialog.close();
    scrollToLatest();
  } catch (error) {
    if (seq !== chatSaveSeq) return;
    toast('读取对话失败：' + describeError(error), 'error');
    loadChatSessions();
  }
}

async function deleteChatSession(id) {
  if (deletingHistory || !id || !confirm('删除这条本机对话记录？')) return;
  await removeChatHistory(id);
}

async function clearChatSessions() {
  if (deletingHistory || !CHAT_SESSIONS.length || !confirm('清空全部本机对话历史？此操作不可撤销。')) return;
  await removeChatHistory(null);
}

async function removeChatHistory(id) {
  deletingHistory = true;
  const current = !id || CHAT_SESSION_ID === id;
  // 删除其他记录不应中断本轮生成或丢掉本轮首次保存返回的编号。
  const seq = current || (!lastChatSave && !CHAT_ABORT) ? ++chatSaveSeq : chatSaveSeq;
  ++chatListSeq;
  if (current && CHAT_ABORT) CHAT_ABORT.abort();
  try {
    if (pendingChatSaves.size) await Promise.allSettled([...pendingChatSaves]);
    await api('/api/chat/sessions' + (id ? '/' + encodeURIComponent(id) : ''), { method: 'DELETE' });
    if (current && seq === chatSaveSeq) resetChatSession();
    ++chatListSeq;
    CHAT_SESSIONS = id ? CHAT_SESSIONS.filter(item => item.id !== id) : [];
    renderChatSessionList();
    toast(id ? '已删除对话记录' : '已清空本机对话历史', 'ok');
  } catch (error) {
    toast('删除对话历史失败：' + describeError(error), 'error');
  } finally {
    deletingHistory = false;
  }
}

function openHistoryDialog() {
  renderChatSessionList();
  const dialog = $('history-dialog');
  if (dialog?.showModal) {
    if (!dialog.open) dialog.showModal();
  }
  loadChatSessions();
}

function appendBubble(role, html, extraClass) {
  const box = document.createElement('div');
  box.className = 'bubble ' + role + (extraClass ? ' ' + extraClass : '');
  box.innerHTML = '<div class="bubble-body">' + html + '</div>';
  const log = $('chat-log');
  const host = $('chat-thread') || log;
  host.appendChild(box);
  // 长会话下 DOM 只增不减：多问几十轮之后滚动与重排会越来越卡。保留最近 200 条即可。
  while (log.querySelectorAll('.bubble').length > MAX_BUBBLES) log.querySelector('.bubble').remove();
  scrollToLatest();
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

function nearChatBottom() {
  const log = $('chat-log');
  return log.scrollHeight - log.scrollTop - log.clientHeight <= 56;
}

function syncLatestButton() {
  $('chat-latest').hidden = !$('chat-thread').childElementCount || nearChatBottom();
}

function scrollToLatest() {
  const log = $('chat-log');
  log.scrollTop = log.scrollHeight;
  $('chat-latest').hidden = true;
}

// 必须在更新 DOM 之前判断阅读位置。收尾时来源卡片也可能一次增加好几屏。
function paintChat(update) {
  const follow = nearChatBottom();
  update();
  if (follow) scrollToLatest();
  else syncLatestButton();
}

// 每帧至多重绘一次，最终结果同步渲染，不依赖后台标签页是否仍有动画帧。
function makeStreamPainter(body, prefix = () => '') {
  let text = '';
  let ticking = false;
  let stopped = false;
  const paint = () => {
    ticking = false;
    if (stopped || body.isConnected === false) return;
    paintChat(() => {
      body.innerHTML = prefix() + renderMarkdown(text, []) + '<span class="typing"></span>';
    });
  };
  return {
    push(chunk) {
      text += chunk;
      if (!ticking && !stopped) {
        ticking = true;
        requestAnimationFrame(paint);
      }
    },
    // 已排队的动画帧不能覆盖最终回答或错误提示。
    flush() { stopped = true; return text; }
  };
}

/** 来源只显示「域名 + 末段路径」，完整网址在 title 与链接里，避免一行被长 URL 占满 */
function shortUrl(url) {
  const text = String(url || '');
  try {
    const parsed = new URL(text);
    const parts = parsed.pathname.split('/').filter(Boolean);
    let tail = parts.length ? '/' + parts[parts.length - 1] : '';
    try { tail = decodeURIComponent(tail); } catch (e) { /* 保留原样 */ }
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
  const domains = new Set();
  groups.forEach((group) => {
    const raw = String(group[0].url || '');
    try {
      if (raw) domains.add(new URL(raw).hostname.replace(/^www\./, '').toLowerCase());
    } catch (error) { /* 非 URL 忽略 */ }
  });
  const isMulti = !candidateOnly && groups.size >= 2;
  html += '<details class="references"><summary>' + icon('i-book')
    + (candidateOnly ? '候选资料（回答未提供有效引用）' : '查看依据')
    + ' · ' + groups.size + ' 份 · ' + (webUsed ? '含本次联网抓取' : '本地资料')
    + (isMulti && domains.size >= 2 ? ' <span class="multi-badge">多源对照</span>' : '')
    + '</summary>';
  html += '<div class="cite-list' + (isMulti ? ' is-multi' : '') + '">';
  groups.forEach((group) => {
    const item = group[0];
    const primary = safeHref(item.url);
    const site = siteLabel(primary);
    const links = Array.from(new Set(group.flatMap((r) => r.supporting_urls || [])));
    const title = item.title || '未命名';
    const meta = [item.basis, (site && String(item.basis || '').indexOf(site) < 0) ? site : '',
      item.published_at ? '发布于 ' + item.published_at : '',
      item.version ? '版本 ' + item.version : '', item.summary_origin === 'ai' ? 'AI 摘要' : '',
      item.schedule_note].filter(Boolean);
    html += '<div class="cite-card" data-cite-indices=",' + group.map((r) => esc(r.index)).join(',') + ',">'
      + (candidateOnly ? '' : '<span class="idx">' +
      group.map((r) => '[' + esc(r.index) + ']').join(' ') + '</span>') +
      '<div class="cite-body"><div class="cite-title">' + esc(title) + sourceTag(item.source_type) + '</div>' +
      '<div class="cite-meta">' + esc(meta.join(' · ')) + '</div>' +
      (includeExcerpts ? group.filter(r => r.preview).map(r => '<p class="cite-excerpt">'
        + esc(r.preview) + '</p>').join('') : '') +
      (primary ? linkOrText(primary, icon('i-link') + esc(site ? site + ' · ' + shortUrl(primary) : shortUrl(primary)), primary) : '') +
      links.map((link) => {
        const ls = siteLabel(link);
        return linkOrText(link, '交叉依据 · ' + esc(ls ? ls + ' · ' + shortUrl(link) : shortUrl(link)));
      }).join(' ') +
      (group.length > 1 ? '<div class="muted small">' + Array.from(new Set(group.slice(1).map(r => r.title)))
        .filter(value => value !== title).map(esc).join(' · ') + '</div>' : '') +
      '</div></div>';
  });
  html += '</div></details>';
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
  if (CHAT_ABORT || deletingHistory) return;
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
  const seq = chatSaveSeq;
  CHAT_ABORT = controller;
  $('chat-log').setAttribute('aria-busy', 'true');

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

    const handleEvent = (event) => {
      if (terminal || CHAT_ABORT !== controller || seq !== chatSaveSeq) return;
      if (event.type === 'status') {
        setPhase(event.message);
        paintChat(() => { body.innerHTML = '<p class="muted">' + esc(event.message) + '</p>'; });
      } else if (event.type === 'sources') {
        if (event.version_context && event.version_context !== question) {
          userTurn.version_context = event.version_context;
        }
        citations = Array.isArray(event.citations) ? event.citations : [];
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
        const assistantRec = {
          role: 'assistant',
          content: answerText,
          raw: (review?.stale ? review.message + '\n\n' : '') + answerText,
          citations,
          candidate_sources: candidates,
          web_used: webUsed,
          warnings,
          notice_freshness: review,
          meta,
          degraded: !!event.degraded,
          retrieval: event.retrieval || {},
          question,
          noModel: !allowModel
        };
        paintChat(() => renderAssistantBubble(bubble, assistantRec));
        // 只有服务端确认完成，才把可见的这一轮交给下一次请求并写入本机历史。
        if (answerText) {
          CHAT_HISTORY.push(userTurn, { role: 'assistant', content: answerText, noModel: !allowModel });
          CHAT_HISTORY = CHAT_HISTORY.slice(-12);
          CHAT_RECORDS.push(userTurn, assistantRec);
          CHAT_RECORDS = CHAT_RECORDS.slice(-60);
          saveCurrentSession();
        }
        terminal = true;
      } else if (event.type === 'error') {
        // 流内错误（模型调用失败等）：先停掉节流绘制，
        // 否则排队中的那一帧会在错误提示之后执行，把提示盖回半截回答。
        answer.flush();
        bubble.classList.add('error');
        hidePhase();
        paintChat(() => { body.innerHTML = humanizeError(event.message); });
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
    if (terminal || CHAT_ABORT !== controller || seq !== chatSaveSeq) return;
    // 先落定已经收到的文字：不 flush 的话，排队中的那一帧会在错误提示之后
    // 再执行一次，把「请求失败」盖回成半截回答。
    const partial = answer.flush();
    if (controller.signal.aborted) {
      const cited = new Set(Array.from(partial.matchAll(/\[([1-9]\d{0,2})\]/g), match => Number(match[1])));
      const stoppedRec = {
        citations: citations.filter(item => cited.has(item?.index)),
        web_used: webUsed,
        role: 'assistant',
        content: partial,
        raw: (review?.stale ? review.message + '\n\n' : '') + partial,
        notice_freshness: review,
        stopped: true,
        noModel: !allowModel
      };
      paintChat(() => renderAssistantBubble(bubble, stoppedRec));
      // 中止时也要写入历史：否则下一轮带上的 history 与用户屏幕上看到的内容
      // 不一致，模型会以为对话里没有这一轮。
      CHAT_HISTORY.push(userTurn);
      CHAT_HISTORY.push({ role: 'assistant', content: partial || '（已停止生成）', noModel: !allowModel });
      if (CHAT_HISTORY.length > 12) CHAT_HISTORY = CHAT_HISTORY.slice(-12);
      CHAT_RECORDS.push(userTurn, stoppedRec);
      CHAT_RECORDS = CHAT_RECORDS.slice(-60);
      saveCurrentSession();
    } else {
      bubble.classList.add('error');
      paintChat(() => { body.innerHTML = humanizeError(error); });
    }
  } finally {
    answer.flush();
    // 只有「当前这一轮」才能收尾：并发被拦住后这里是双保险，
    // 防止未来改动引入第二轮时把状态清错。
    if (CHAT_ABORT === controller) {
      CHAT_ABORT = null;
      $('chat-log').removeAttribute('aria-busy');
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
