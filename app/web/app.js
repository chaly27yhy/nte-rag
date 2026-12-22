'use strict';

/* ------------------------------------------------------------------ */
/* 主题（暗 / 亮 / 跟随系统，持久化在后端配置里）                        */
/* ------------------------------------------------------------------ */

// 本地端口每次启动都随机，localStorage 的源会变，所以状态一律存在服务端配置里。
let THEME_MODE = 'dark';
const SYSTEM_DARK = (window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null);

function resolveTheme(mode) {
  if (mode === 'system') return (SYSTEM_DARK && SYSTEM_DARK.matches) ? 'dark' : 'light';
  return mode === 'light' ? 'light' : 'dark';
}

function paintTheme() {
  const resolved = resolveTheme(THEME_MODE);
  document.documentElement.dataset.theme = resolved;
  refreshScene();
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', getComputedStyle(document.documentElement).getPropertyValue('--bg').trim());
  const toggle = $('theme-toggle');
  if (toggle) {
    const next = resolved === 'dark' ? '亮色' : '暗色';
    const label = '切换到' + next + '主题';
    toggle.setAttribute('aria-label', label);
    toggle.setAttribute('title', label);
    const use = toggle.querySelector('use');
    if (use) use.setAttribute('href', resolved === 'light' ? '#i-sun' : '#i-theme');
  }
  document.querySelectorAll('#theme-seg [data-theme-opt]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.themeOpt === THEME_MODE);
    btn.setAttribute('aria-pressed', String(btn.dataset.themeOpt === THEME_MODE));
  });
}

function applyTheme(mode, persist) {
  THEME_MODE = (mode === 'light' || mode === 'system') ? mode : 'dark';
  paintTheme();
  if (persist) saveConfig({ ui: { theme: THEME_MODE } }, '主题已保存');
}

if (SYSTEM_DARK && SYSTEM_DARK.addEventListener) {
  SYSTEM_DARK.addEventListener('change', () => { if (THEME_MODE === 'system') paintTheme(); });
}

/* ------------------------------------------------------------------ */
/* 壁纸（只读取用户本机图片；上传到用户自己的数据目录，不随程序分发）    */
/* ------------------------------------------------------------------ */

function wallpaperUrl() { return '/api/ui/wallpaper?v=' + Date.now(); }

function applyWallpaper(ui) {
  const cfgUi = ui || {};
  const hasFile = !!cfgUi.wallpaper_file;
  const enabled = hasFile && cfgUi.wallpaper_enabled !== false;
  const dim = (typeof cfgUi.wallpaper_dim === 'number') ? cfgUi.wallpaper_dim : 0.6;
  const fit = cfgUi.wallpaper_fit === 'cover' ? 'cover' : 'contain';
  const root = document.documentElement;
  const url = hasFile ? wallpaperUrl() : '';   // 背景与预览共用同一个地址（带 ?v= 破缓存）
  root.style.setProperty('--wp-dim', String(dim));
  // 背景适配：contain=整张可见（.wp-fill 模糊铺底补满留白）；cover=铺满裁切
  root.style.setProperty('--wp-fit', fit);
  document.body.classList.toggle('wp-fit-cover', fit === 'cover');
  document.querySelectorAll('#wp-fit [data-fit]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.fit === fit);
  });
  if (enabled) {
    root.style.setProperty('--wp-image', 'url("' + url + '")');
    document.body.classList.add('has-wallpaper');
  } else {
    root.style.setProperty('--wp-image', 'none');
    document.body.classList.remove('has-wallpaper');
  }
  if ($('wp-enabled')) $('wp-enabled').checked = enabled;
  if ($('wp-state')) {
    $('wp-state').textContent = hasFile ? (enabled ? '已启用' : '已导入（未启用）') : '未设置';
  }
  if ($('wp-dim')) $('wp-dim').value = String(dim);
  if ($('wp-dim-value')) $('wp-dim-value').textContent = Math.round(dim * 100) + '%';
  const preview = $('wp-preview');
  if (preview) {
    // 预览用背景图方式画（= style.css 的 .wp-preview：contain + 居中）。
    // 早先用 <img> + object-fit，在「aspect-ratio + max-height」的网格里高度可能退化成
    // 自然高度，竖图会被 overflow:hidden 裁掉下半部分（用户实测反馈），所以改成背景图。
    if (hasFile) {
      preview.style.backgroundImage = 'url("' + url + '")';
      preview.innerHTML = '';
    } else {
      preview.style.backgroundImage = '';
      preview.innerHTML = '<span class="muted small">还没有设置壁纸</span>';
    }
  }
}

/** 输入框跟着内容长高（最多 40vh），避免长问题只看得到一小半 */
function autoGrowQuestion() {
  const box = $('question');
  if (!box) return;
  box.style.height = 'auto';
  const max = Math.round(window.innerHeight * 0.4);
  box.style.height = Math.min(box.scrollHeight, max) + 'px';
  box.style.overflowY = box.scrollHeight > max ? 'auto' : 'hidden';
}

async function uploadWallpaper(file) {
  const allowed = ['image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/bmp'];
  const type = (file.type || '').toLowerCase();
  if (allowed.indexOf(type) < 0) {
    toast('只支持 JPG / PNG / WebP / GIF / BMP 格式的图片', 'error');
    return;
  }
  if (file.size > 12 * 1024 * 1024) {
    toast('图片太大（上限 12 MB），请先压缩后再试', 'error');
    return;
  }
  if ($('wp-state')) $('wp-state').textContent = '正在导入…';
  try {
    // 直接发送原始字节 + 正确的 content-type，服务端不需要 multipart 解析器
    const result = await api('/api/ui/wallpaper', { method: 'POST', headers: { 'Content-Type': type }, body: file });
    applyWallpaper((result.config || {}).ui || {});
    toast('壁纸已导入', 'ok');
  } catch (error) {
    if ($('wp-state')) $('wp-state').textContent = '导入失败';
    toast('导入失败：' + describeError(error), 'error');
  } finally {
    // 清空选择框：不清的话再次选同一张图不会触发 change，看起来像「点了没反应」
    if ($('wp-file')) $('wp-file').value = '';
  }
}

/* ------------------------------------------------------------------ */
/* 标签页                                                              */
/* ------------------------------------------------------------------ */

/**
 * 切页签。focus 为真时把焦点交给新页签按钮本身——键盘用户用方向键切换后，
 * 焦点必须跟着走，否则下一次按键还作用在旧页签上。
 */
function switchTab(name, focus) {
  document.querySelectorAll('.tab').forEach((btn) => {
    const active = btn.dataset.tab === name;
    btn.classList.toggle('active', active);
    // 读屏用户可以直接获知当前页签。
    btn.setAttribute('aria-selected', active ? 'true' : 'false');
    btn.setAttribute('tabindex', active ? '0' : '-1');
    if (active && focus) btn.focus();
  });
  document.querySelectorAll('.panel').forEach((panel) => panel.classList.toggle('active', panel.id === 'panel-' + name));
  if (name === 'kb') { openLibrary(LIB_VIEW); }
  if (name === 'timeline' || name === 'compare') { loadPlayer(); }
  if (name === 'update') { loadTopics(); loadSources(); loadUpdateStatus(); }
  if (name === 'settings') { loadConfig(); }
  if (name === 'about') { renderAbout(); }
  // 回到问答页就换一批推荐问题，用户每次看到的都不一样
  if (name === 'chat') { renderStarterAsks(); loadPlayer(); }
}

/* ------------------------------------------------------------------ */
/* 状态与总览                                                          */
/* ------------------------------------------------------------------ */

function renderStatusPills() {
  if (!APP_STATE) return;
  $('library-pin').hidden = !APP_STATE.library_pending;
  $('tab-kb').setAttribute('aria-label', APP_STATE.library_pending ? '资料维护，有待确认的预览' : '资料维护');
  const notice = APP_STATE.notice_date;
  $('model-choice').hidden = !APP_STATE.llm_ready;
  for (const section of ['topic', 'source']) {
    $(section + '-model-choice').hidden = !APP_STATE.llm_ready;
    $(section + '-model-note').hidden = !!APP_STATE.llm_ready;
  }
  if (!APP_STATE.llm_ready) $('source-model').checked = false;
  const useModel = APP_STATE.llm_ready && $('allow-model').checked;
  const mode = useModel ? '模型已配置' : '本地检索';
  $('answer-mode').textContent = mode;
  $('answer-mode').title = useModel ? '模型可用于整理资料' : '使用资料检索，不调用模型';
  $('notice-date').textContent = notice ? '公告至 ' + notice.replace(/-/g, '.') : '暂无公告';
  $('notice-date').title = '本机收录的最新国服公告发布日期';
  const review = APP_STATE.notice_freshness;
  const badge = $('notice-freshness');
  badge.hidden = !review;
  if (review) {
    const offlineOnly = !!review.stale && review.reason === '本机尚未完整核对官网' && !APP_STATE.official_sync?.enabled;
    badge.textContent = review.label;
    badge.classList.toggle('is-stale', review.stale);
    badge.classList.toggle('is-offline-note', offlineOnly);
    badge.title = review.message;
    badge.setAttribute('aria-label', review.message);
  }
  renderOfficialState(APP_STATE.official_sync || {});
  $('version-line').textContent = 'NTE · RAG　' + String(APP_STATE.version || '').replace(/\.0$/, '');
  $('first-run-hint').textContent = useModel
    ? '提问将由已配置的模型整理。本次联网补查可单独选择。'
    : APP_STATE.llm_ready ? '本页已关闭模型整理。联网补查可单独选择。'
    : APP_STATE.official_sync?.running ? '正在同步国服公告。现在提问会先查已保存的资料。'
    : APP_STATE.official_sync?.enabled && ['failed', 'partial'].includes(APP_STATE.official_sync.state)
      ? '上次官网检查未完成，当前使用本机资料。可在「联网更新」中重试。'
      : '无需接入模型，可直接查角色属性、比较初始数值或查看公告原文。';
}

function loadState(priority) {
  // 状态徽标是后台轮询的目标：优先级 'low' 时，若用户正在发起提问或保存设置
  // （同一个 key 上有更高优先级的请求在飞），这次轮询直接跳过。
  return latestOnly('state', () => api('/api/state'), undefined, {
    priority: priority,
    paint: (state) => { APP_STATE = state; renderStatusPills(); renderSeedImport(); }
  });
}

/* ------------------------------------------------------------------ */
/* 事件绑定与初始化                                                    */
/* ------------------------------------------------------------------ */

function bindEvents() {
  $('tabs').addEventListener('click', (event) => {
    const btn = event.target.closest('.tab');
    if (btn) switchTab(btn.dataset.tab);
  });
  // 页签是 roving tabindex：只有当前页签在 Tab 序列里，所以必须自己处理
  // 方向键。没有这段时键盘用户根本无法切页（非活动页签 tabindex=-1，
  // 而 Tab 已经走到页签栏之外）。
  $('tabs').addEventListener('keydown', (event) => {
    const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
    const tabs = Array.prototype.slice.call(document.querySelectorAll('.tab'));
    const current = tabs.indexOf(document.activeElement);
    if (current < 0) return;
    let next = null;
    if (event.key in keys) next = (current + keys[event.key] + tabs.length) % tabs.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = tabs.length - 1;
    if (next === null) return;
    event.preventDefault();
    switchTab(tabs[next].dataset.tab, true);
  });

  $('send-btn').addEventListener('click', sendQuestion);
  $('question').addEventListener('keydown', (event) => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); sendQuestion(); }
  });
  $('question').addEventListener('input', autoGrowQuestion);
  $('question').addEventListener('paste', () => setTimeout(autoGrowQuestion, 0));

  $('fact-more').addEventListener('click', () => loadFacts(true));
  $('doc-more').addEventListener('click', () => loadDocuments(true));
  $('fact-refresh').addEventListener('click', loadFacts);
  $('fact-search').addEventListener('keydown', (e) => { if (e.key === 'Enter') loadFacts(); });
  $('fact-status').addEventListener('change', loadFacts);
  $('fact-add-toggle').addEventListener('click', () => editFact(null));
  $('fact-cancel').addEventListener('click', () => {
    editingFact = null;
    $('fact-editor').classList.add('hidden');
  });
  $('fact-save').addEventListener('click', async () => {
    const title = $('fact-title').value.trim();
    const answer = $('fact-answer').value.trim();
    if (!title || !answer) { toast('标题与内容都不能为空', 'error'); return; }
    // 保存失败（令牌失效 / 服务已退出 / 服务端拒绝）必须说出来并保留输入：
    // 原来是裸 await，失败只剩一条 console error，编辑器还开着、字段还在，
    // 用户不知道到底存没存，往往反复点「保存」。
    const entry = editingFact;
    const body = {title, answer, topic: $('fact-topic').value.trim(), tags: $('fact-tags').value.trim(),
      source_url: $('fact-url').value.trim()};
    try {
      $('fact-save').disabled = true;
      if (entry) {
        await api('/api/kb/facts/' + entry.id, {method:'PUT', body: {...body, updated_at:entry.updated_at, reading:entry.reading}});
      } else await api('/api/kb/facts', {method:'POST', body});
    } catch (error) {
      toast('保存失败：' + describeError(error), 'error');
      return;
    } finally { $('fact-save').disabled = false; }
    editingFact = null;
    $('fact-title').value = ''; $('fact-topic').value = ''; $('fact-tags').value = ''; $('fact-url').value = ''; $('fact-answer').value = '';
    $('fact-editor').classList.add('hidden');
    toast(entry ? '已保存。可从快照恢复编辑前记录。' : '已添加', 'ok');
    loadFacts(); loadStats(); loadPlayer(); refreshLibrary();
  });
  $('doc-refresh').addEventListener('click', loadDocuments);
  $('doc-search').addEventListener('keydown', (e) => { if (e.key === 'Enter') loadDocuments(); });

  // 知识库/主题的删除按钮：事件委托。
  // 原来每渲染一次列表就 querySelectorAll 一遍、给每行单独 addEventListener，
  // 刷新后监听器随旧节点一起丢掉、白建一遍；改成在容器上委托一次。
  $('fact-list').addEventListener('click', (event) => {
    const edit = event.target.closest('[data-edit-fact]');
    if (edit) {
      const fact = kbPages.get('fact')?.cache.get(Number(edit.dataset.editFact));
      if (fact) editFact(fact);
      return;
    }
    const btn = event.target.closest && event.target.closest('[data-del-fact]');
    if (!btn) return;
    deleteFact(btn.dataset.delFact);
  });
  $('doc-list').addEventListener('toggle', (event) => {
    if (event.target.matches('[data-chunks]')) revealDocument(event.target);
  }, true);
  $('doc-list').addEventListener('click', (event) => {
    const btn = event.target.closest && event.target.closest('[data-del-doc]');
    if (!btn) return;
    deleteDocument(btn.dataset.delDoc);
  });
  $('topic-chips').addEventListener('click', (event) => {
    const btn = event.target.closest && event.target.closest('[data-del-topic]');
    if (!btn) return;
    deleteTopic(btn.dataset.delTopic);
  });

  bindPackSelection();
  $('kb-export').addEventListener('click', exportKnowledgeBase);

  $('update-run').addEventListener('click', async () => {
    const note = !APP_STATE?.llm_ready ? '未接入模型，本次只抓取正文和表格。'
      : $('topic-model').checked ? '本次允许提炼，可能使用已配置的模型。' : '本次已关闭模型提炼。';
    if (!confirm('主题更新会联网搜索并直接更新本机资料，搜索服务可能计费。' + note + '继续吗？')) return;
    try {
      const result = await api('/api/update/run', { method: 'POST', body: {} });
      toast(result.started ? '已开始更新' : (result.reason || '无法启动'), result.started ? 'ok' : 'error');
      loadUpdateStatus();
    } catch (error) { toast('启动失败：' + describeError(error), 'error'); }
  });
  $('update-enabled').addEventListener('change', async () => {
    const enabled = $('update-enabled').checked;
    // 两个开关必须一致：保存失败时要把两边都退回去，
    // 否则界面显示「已启用」而服务端仍是旧值，下次打开又变回来。
    $('auto-enabled').checked = enabled;
    if (!(await saveConfig({ auto_update: { enabled: enabled } }, '自动更新设置已保存'))) {
      $('update-enabled').checked = !enabled;
      $('auto-enabled').checked = !enabled;
    }
  });
  $('topic-add').addEventListener('click', async () => {
    const topic = $('topic-input').value.trim();
    if (!topic) return;
    // 服务端拒绝时要说出来、且不要把输入框清空（原先是裸 await：
    // 添加失败后输入框被清掉、界面毫无提示，看起来像按钮坏了）。
    try {
      await api('/api/topics', { method: 'POST', body: { topic } });
    } catch (error) {
      toast('添加失败：' + describeError(error), 'error');
      return;
    }
    $('topic-input').value = '';
    loadTopics();
  });
  $('sources-refresh').addEventListener('click', loadSources);
  $('sources-run').addEventListener('click', runSourceIngest);

  $('llm-preset').addEventListener('change', () => applyPreset(false));
  $('llm-base').addEventListener('input', () => {
    clearDraftKey(localWithoutKey(currentPreset(), $('llm-base').value)
      ? '默认本机地址可留空 Key。' : '服务地址已修改，请确认地址并重新填写该服务的 Key。');
    resetModelOptions('llm');
  });
  $('llm-key').addEventListener('input', () => resetModelOptions('llm'));
  $('llm-models').addEventListener('click', pullModels);
  $('blocked-save').addEventListener('click', saveBlockedDomains);

  /* --- 主题 --- */
  bindAppearance();
  $('theme-toggle').addEventListener('click', () => {
    applyTheme(resolveTheme(THEME_MODE) === 'dark' ? 'light' : 'dark', true);
  });
  document.querySelectorAll('#theme-seg [data-theme-opt]').forEach((btn) => {
    btn.addEventListener('click', () => applyTheme(btn.dataset.themeOpt, true));
  });

  /* --- 壁纸（高级，默认关闭；只读取用户本机图片） --- */
  $('wp-pick').addEventListener('click', () => $('wp-file').click());
  $('wp-file').addEventListener('change', async () => {
    const file = $('wp-file').files && $('wp-file').files[0];
    $('wp-file').value = '';
    if (file) await uploadWallpaper(file);
  });
  $('wp-clear').addEventListener('click', async () => {
    // 和知识库里的删除保持一致：先确认再动手，误点不可撤销
    if (!confirm('确定要清除当前壁纸吗？')) return;
    try {
      const result = await api('/api/ui/wallpaper', { method: 'DELETE' });
      applyWallpaper((result.config || {}).ui || {});
      toast('壁纸已清除', 'ok');
    } catch (error) { toast('清除失败：' + describeError(error), 'error'); }
  });
  $('wp-enabled').addEventListener('change', async () => {
    const enabled = $('wp-enabled').checked;
    // 保存失败要把开关拨回去，否则界面显示「壁纸已启用」而服务端还是关的
    if (!(await saveConfig({ ui: { wallpaper_enabled: enabled } }, enabled ? '壁纸已启用' : '壁纸已关闭'))) {
      $('wp-enabled').checked = !enabled;
    }
  });
  $('wp-dim').addEventListener('input', () => {
    const value = parseFloat($('wp-dim').value) || 0;
    $('wp-dim-value').textContent = Math.round(value * 100) + '%';
    document.documentElement.style.setProperty('--wp-dim', String(value));
  });
  $('wp-dim').addEventListener('change', () => {
    saveConfig({ ui: { wallpaper_dim: parseFloat($('wp-dim').value) || 0 } }, '背景压暗已保存');
  });
  document.querySelectorAll('#wp-fit [data-fit]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const fit = btn.dataset.fit === 'cover' ? 'cover' : 'contain';
      applyWallpaper(Object.assign({}, (CURRENT_CONFIG || {}).ui || {}, { wallpaper_fit: fit }));
      await saveConfig(
        { ui: { wallpaper_fit: fit } },
        fit === 'cover' ? '背景改为「铺满裁切」' : '背景改为「完整显示」',
      );
    });
  });

  /* --- 问答增强：停止生成 / 复制回答 / 示例问题 / 本机对话历史 --- */
  $('stop-btn').addEventListener('click', () => { if (CHAT_ABORT) CHAT_ABORT.abort(); });
  if ($('chat-history-btn')) $('chat-history-btn').addEventListener('click', openHistoryDialog);
  if ($('history-close')) $('history-close').addEventListener('click', () => $('history-dialog').close());
  if ($('history-clear')) $('history-clear').addEventListener('click', clearChatSessions);
  if ($('recent-chats')) {
    $('recent-chats').addEventListener('click', (event) => {
      const openBtn = event.target.closest && event.target.closest('[data-open-history]');
      if (openBtn) { openHistoryDialog(); return; }
      const item = event.target.closest && event.target.closest('[data-restore-session]');
      if (item) restoreChatSession(item.dataset.restoreSession);
    });
  }
  if ($('history-list')) {
    $('history-list').addEventListener('click', (event) => {
      const del = event.target.closest && event.target.closest('[data-delete-session]');
      if (del) { deleteChatSession(del.dataset.deleteSession); return; }
      const item = event.target.closest && event.target.closest('[data-restore-session]');
      if (item) restoreChatSession(item.dataset.restoreSession);
    });
  }
  $('allow-model').addEventListener('change', () => {
    renderStatusPills();
    toast($('allow-model').checked ? '已允许模型整理，不带入关闭期间的对话' : '本页已关闭模型整理，原配置保留', 'ok');
  });
  $('seed-retry').addEventListener('click', retrySeedImport);
  $('chat-log').addEventListener('click', (event) => {
    const chip = event.target.closest && event.target.closest('[data-cite-idx]');
    if (chip) {
      const bubble = chip.closest('.bubble');
      const idx = chip.dataset.citeIdx;
      const details = bubble && bubble.querySelector('.sources details.references');
      if (details) {
        details.open = true;
        const card = details.querySelector('.cite-card[data-cite-indices*=",' + idx + ',"]');
        if (card) {
          card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
          card.classList.remove('cite-highlight');
          void card.offsetWidth;
          card.classList.add('cite-highlight');
          setTimeout(() => card.classList.remove('cite-highlight'), 1600);
        }
      }
      return;
    }
    const button = event.target.closest && event.target.closest('[data-copy-answer]');
    if (!button) return;
    const bubble = button.closest('.bubble');
    const text = (bubble && bubble.dataset.raw) || '';
    if (!text) { toast('没有可复制的内容', 'error'); return; }
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text)
        .then(() => toast('已复制回答', 'ok'), () => toast('复制失败，请手动选中文字', 'error'));
    } else { toast('当前环境不支持自动复制，请手动选中', 'error'); }
  });
  $('starter-asks').addEventListener('click', (event) => {
    const chip = event.target.closest && event.target.closest('[data-ask]');
    if (!chip) return;
    const question = $('question');
    if (question.value.trim()) {
      question.focus();
      toast('输入框中有未发送的内容。清空后可使用推荐问题。');
      return;
    }
    if (CHAT_ABORT) return;
    question.value = chip.dataset.ask;
    autoGrowQuestion();
    sendQuestion();
  });

  /* --- 首启向导 --- */
  $('wizard-reopen').addEventListener('click', wizardOpen);
  $('wizard-provider').addEventListener('change', wizardSyncProvider);
  $('wizard-key').addEventListener('input', () => resetModelOptions('wizard'));
  $('wizard-model').addEventListener('input', resetWizardTest);
  $('wizard-base').addEventListener('input', () => {
    resetModelOptions('wizard');
    $('wizard-key').placeholder = localWithoutKey(PROVIDER_MAP[$('wizard-provider').value], $('wizard-base').value)
      ? '默认本机地址可留空，直接下一步' : '输入所选服务的 Key';
    if ($('wizard-key').value) {
      $('wizard-key').value = '';
      $('wizard-key-note').textContent = '服务地址已修改，请确认地址并重新填写该服务的 Key。';
    }
  });
  $('wizard-next').addEventListener('click', wizardNext);
  $('wizard-back').addEventListener('click', wizardBack);
  $('wizard-test').addEventListener('click', wizardTest);
  $('wizard-fetch').addEventListener('click', wizardFetchModels);
  $('wizard-skip').addEventListener('click', wizardUseOffline);
  $('wizard-official').addEventListener('click', () => wizardUseLocal(true));
  $('wizard-connect').addEventListener('click', wizardSetup);
  $('wizard-cancel').addEventListener('click', wizardCancel);
  // 点已完成的步骤徽标也能回去改（等价于「上一步」）
  document.querySelectorAll('#wizard .wizard-step').forEach((el) => {
    const jumpBack = () => {
      const n = Number(el.dataset.step);
      if (!WIZARD_SAVING && n < WIZARD_STEP) wizardShowStep(n);
    };
    el.addEventListener('click', jumpBack);
    el.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); jumpBack(); }
    });
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !$('wizard').classList.contains('hidden')) wizardCancel();
    if (event.key === 'Tab') wizardTrapTab(event);
  });
  $('llm-save').addEventListener('click', () => saveConfig({ llm: llmPayload() }, '模型设置已保存'));
  bindTestButton('llm-test', '/api/config/test-llm', llmPayload, '连接成功', '连接失败');

  $('search-save').addEventListener('click', () => saveConfig({ search: searchPayload() }, '搜索设置已保存'));
  bindTestButton('search-test', '/api/config/test-search', searchPayload, '搜索可用', '搜索不可用');

  $('misc-save').addEventListener('click', () => saveConfig(miscPayload(), '设置已保存'));
}

/**
 * 「测试连接」按钮：三个测试按钮原来是三段几乎一样的复制粘贴，
 * 只要有一处改了提示或错误处理，另外两处就会不一致。统一走这里。
 */
function connectionReport(result, caption, outdated) {
  const ok = !!result.ok;
  const info = [result.model || result.provider || ''];
  if (Number.isFinite(result.latency_ms) && result.latency_ms > 0) {
    info.push(result.latency_ms < 1000 ? result.latency_ms + ' 毫秒' : (result.latency_ms / 1000).toFixed(1) + ' 秒');
  }
  if (Array.isArray(result.results)) info.push(result.results.length + ' 条搜索结果');
  const note = ok ? result.sample : (result.error || result.errors?.[0] || '请核对设置后重试。');
  return '<div class="connection-state ' + (ok && !outdated ? 'connected' : 'attention') + '">'
    + icon(ok && !outdated ? 'i-check' : 'i-warn') + '<b>' + esc(caption) + '</b>'
    + '<span>' + esc(info.filter(Boolean).join(' · ')) + '</span></div>'
    + (outdated ? '<p>这是修改前的测试结果。请重新测试当前设置。</p>' : '')
    + (note ? '<p>' + esc(ok ? '服务回复「' + note + '」' : note) + '</p>' : '')
    + '<details><summary>查看技术详情</summary><pre class="log small">'
    + esc(JSON.stringify(result, null, 2)) + '</pre></details>';
}

function bindTestButton(buttonId, endpoint, payload, okText, failText) {
  const button = $(buttonId);
  if (!button) return;
  button.addEventListener('click', async () => {
    if (button.disabled) return;
    button.disabled = true;
    button.setAttribute('aria-busy', 'true');
    const box = $(buttonId + '-result');
    if (box) {
      box.classList.remove('hidden');
      box.textContent = '正在测试…';
    }
    try {
      const draft = payload();
      const result = await api(endpoint, { method: 'POST', body: draft });
      const outdated = JSON.stringify(draft) !== JSON.stringify(payload());
      const caption = result.ok ? okText : failText;
      if (box) box.innerHTML = connectionReport(result, caption, outdated);
      if (!outdated) toast(caption, result.ok ? 'ok' : 'error');
    } catch (error) {
      if (box) box.textContent = describeError(error);
      else toast(describeError(error), 'error');
    } finally {
      button.disabled = false;
      button.setAttribute('aria-busy', 'false');
    }
  });
}

async function init() {
  bindEvents();
  initCombos();
  bindPlayer();
  bindLibrary();
  try {
    // 先拿到状态与服务商预设，再回填设置，否则下拉框是空的。
    // 先读取本机可用图片，避免角色封面加载前短暂显示风景。
    await loadState();
    await Promise.all([loadProviders(), loadArtwork()]);
    await Promise.all([loadConfig(), loadPlayer(), loadChatSessions()]);
  } catch (error) {
    toast('初始化失败：' + describeError(error), 'error');
  }
  maybeShowWizard();
  renderStarterAsks();
  let round = 0;
  polling = setInterval(() => {
    if (!document.hidden && (++round % 10 === 0 || APP_STATE?.official_sync?.running)) refreshNotices();
    // 轮询用 'low'：用户正在提问或保存时，这两次请求直接跳过，
    // 免得把用户操作刚拿到的状态覆盖成轮询那一份。
    if (document.querySelector('#panel-update.active')) loadUpdateStatus('low');
    if (document.querySelector('#panel-kb.active') && LIB_VIEW === 'browse') loadStats('low');
    if (document.querySelector('#panel-kb.active') && LIB_VIEW === 'manage' && LIB_DATA?.checking) refreshLibrary();
  }, 3000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshNotices(); });
}

// 关窗/刷新时收掉定时器与向导留下的 inert，避免重新加载后页面还是「不可交互」的
window.addEventListener('beforeunload', () => {
  if (polling) { clearInterval(polling); polling = null; }
  wizardSetBackgroundInert(false);
});

document.addEventListener('DOMContentLoaded', init);
