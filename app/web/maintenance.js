'use strict';

/* 数据版本、快照与复核入口。服务端预演令牌只由本窗口的确认操作提交。 */
let LIB_VIEW = 'manage';
let LIB_DATA = null;
let libraryTicket = 0;
let libraryBusy = false;
let lastCheck = null;
const changeLabels = {
  added: '新增', metadata: '补充字段', superseded: '已合并', revoked: '停用', removed: '移出',
  conflict: '存在分歧', replaced: '替换', held: '暂缓', reviewed: '已核对',
};
const trafficLabels = {
  ok: '正常', partial: '部分成功', blocked: '访问受限', no_links: '未匹配链接', failed: '读取失败',
  empty: '无新内容', paused: '已停用',
};

function localTimestamp(value) {
  if (!value) return '尚未检查';
  const stamp = new Date(value);
  return Number.isNaN(stamp.valueOf()) ? fmtTime(value) : stamp.toLocaleString('zh-CN', {hour12: false});
}

function libraryNote(message, error) {
  const line = $('library-feedback');
  line.textContent = message || '';
  line.classList.toggle('hidden', !message);
  line.classList.toggle('is-error', !!error);
}

function countLine(stats, previous) {
  if (!stats) return '';
  const groups = [['documents', '篇资料', 'i-book'], ['chunks', '段正文', 'i-file'], ['facts', '条有效事实', 'i-check']];
  return '<div class="library-totals">' + groups.map(([key, label, symbol]) => {
    const n = Number(stats[key]) || 0;
    const diff = previous ? n - previous[key] : 0;
    return '<span>' + icon(symbol) + '<b>' + n + '</b><small>' + label + '</small>'
      + (diff ? '<i class="' + (diff > 0 ? 'gain' : 'loss') + '">' + (diff > 0 ? '+' : '') + diff + '</i>' : '') + '</span>';
  }).join('') + '</div>';
}

function renderLibraryTotals(data) {
  const current = data.stats;
  const recent = data.changes[0];
  const counts = ['facts', 'chunks', 'documents'];
  const history = recent?.before && recent.after && counts.some(k => recent.before[k] > 0)
    && counts.every(k => current[k] === recent.after[k]);
  const split = history && recent.merged && counts.some(k => recent.merged[k] !== recent.after[k]);
  const views = history ? {before: '原库', ...(split ? {merged: '合并后'} : {}), after: split ? '整理后' : '现有资料'} : {};
  $('library-summary').innerHTML = '<div class="desk-heading"><div><div class="mini-label">国服 · 本机资料库</div>'
    + '<h3>' + esc(data.edition || '尚未载入内置资料') + '</h3></div>'
    + (history ? '<div class="segment" role="group" aria-label="最近一次变更">'
      + Object.entries(views).map(([key, name]) => '<button data-totals="' + key + '" aria-pressed="'
        + (key === 'after') + '">' + name + '</button>').join('') + '</div>' : '')
    + '</div><div data-library-counts>' + countLine(current) + '</div>'
    + '<div class="summary-meta">最新收录公告　' + esc(data.notice_date || '暂无日期')
    + '　 · 　' + esc(data.snapshots.length) + ' 份本地快照'
    + (history ? '　 · 　最近变更为' + esc(recent.label) : '') + '</div>'
    + (data.packs.length ? '<p class="muted small">已导入本地批次　' + esc(data.packs.join('、')) + '</p>' : '')
    + (data.paused_seed ? '<p class="weak">正在使用已恢复的旧库。核对内置资料并确认后可重新升级。</p>' : '');
}

function changeSummary(item) {
  return Object.entries(item.summary || {}).map(([k, n]) => {
    let detail = String(n);
    if (['added', 'revoked', 'removed'].includes(k)) {
      const rows = (item.items || []).filter(x => x.action === k);
      const docs = item.documents ? item.documents[k] || 0 : rows.filter(x => x.kind === 'document').length;
      if (item.documents || n === rows.length) detail = [docs ? docs + ' 篇资料' : '', n > docs ? (n - docs) + ' 条事实' : ''].filter(Boolean).join('、');
    }
    return '<span class="action-chip act-' + esc(k) + '">' + esc(changeLabels[k] || k)
      + ' ' + esc(detail) + '</span>';
  }).join('')
    + (item.duplicates ? '<span class="action-chip">重复 ' + esc(item.duplicates) + '</span>' : '');
}

function renderChange(item) {
  const before = item.before ? '<p><b>原记录</b> ' + esc(item.before) + '</p>' : '';
  const after = item.after ? '<p><b>检查后</b> ' + esc(item.after) + '</p>' : '';
  return '<details class="change-line"><summary><span class="action-chip act-' + esc(item.action) + '">'
    + esc(changeLabels[item.action] || item.action) + '</span><span>' + esc(item.title) + '</span></summary>'
    + before + after + (item.url ? sourceAnchor(item.url) : '')
    + (item.old_url && item.old_url !== item.url ? ' ' + sourceAnchor(item.old_url, '旧来源') : '') + '</details>';
}

function renderRestoreChanges(changes) {
  if (!changes) return '';
  const names = {topic_queue: '补查队列', update_logs: '更新日志', fact_links: '交叉依据'};
  return '<div class="muted small">' + Object.entries(names).map(([key, name]) => {
    const row = changes[key];
    if (!row) return '';
    return '<p>' + name + '　' + Number(row.before) + ' → ' + Number(row.after)
      + '　新增 ' + Number(row.added) + ' · 变更 ' + Number(row.changed) + ' · 移出 ' + Number(row.removed) + '</p>';
  }).join('') + '</div>';
}

function renderDifference(item) {
  const entries = item.items || [];
  const messages = item.errors || [];
  return '<div class="change-strip">' + changeSummary(item) + '</div>' + renderRestoreChanges(item.restore_changes)
    + '<div class="muted small">' + (item.network ? '已发起联网检查' : '本机处理')
    + ' · ' + (item.model_pages ? '模型提炼 ' + esc(item.model_pages) + ' 页' : '没有调用模型') + '</div>'
    + (messages.length ? '<details class="check-errors" open><summary>检查提示 · ' + messages.length
      + ' 条</summary>' + messages.map(m => '<p>' + esc(m) + '</p>').join('') + '</details>' : '')
    + (entries.length ? '<details class="references"><summary>' + icon('i-book') + '逐项查看 · '
      + (item.total > entries.length ? '前 ' + entries.length + ' 条，共 ' + esc(item.total) : entries.length)
      + ' 条</summary>' + entries.map(renderChange).join('') + '</details>' : '');
}

function renderProposal(state) {
  if (!state) return '';
  const record = state.mode === 'restore';
  const label = state.token ? (record ? '快照恢复预览' : '合并预览') :
    (state.errors?.length ? '检查结束，部分来源未能读取' : '检查结束，无需写入');
  return '<article class="sheet proposal"><div class="desk-heading"><h3>' + label + '</h3>'
    + '<span class="mini-label">' + (state.scheduled ? '定期检查 · ' : '') + esc(state.label) + '</span></div>'
    + (state.import_notice ? '<p class="weak" role="status">' + esc(state.import_notice.message) + '</p>' : '')
    + countLine(state.after, state.before) + renderDifference(state)
    + (state.token ? '<div class="action-strip"><button data-proposal="commit" class="primary">'
      + (record ? '确认恢复' : '确认合并') + '</button><button data-proposal="cancel">取消预览</button>'
      + '<span class="muted small">写入前自动备份。' + (record ? '保留当前收藏和手动主题设置。资料、补查队列和更新日志将恢复到快照时的状态。' : '')
      + '</span></div>' : '') + '</article>';
}

function renderHistory(items) {
  const lines = items.map((item, i) => '<details class="sheet history-entry"' + (i ? '' : ' open')
    + '><summary><b>' + esc(item.label) + '</b><span class="muted small">' + esc(localTimestamp(item.at))
    + '</span></summary>' + renderDifference(item)
    + (item.backup && LIB_DATA?.snapshots?.some(s => s.id === item.backup) ? '<button class="ghost" data-restore="' + esc(item.backup) + '">查看变更前快照</button>' : '')
    + '</details>');
  return lines.length ? '<h3 class="block-label">最近的变更</h3>' + lines.join('') : '';
}

function renderHealth(data) {
  const notes = s => {
    const metrics = s.checked_at ? '<div class="source-metrics"><span>最近检查　' + esc(localTimestamp(s.checked_at))
      + '</span><span>最后成功　' + esc(s.last_success ? localTimestamp(s.last_success) : '暂无')
      + '</span></div><div class="muted small">' + [['links', '发现链接'], ['reused', '直接复用'], ['pages', '读取正文'],
        ...(s.rechecked !== undefined ? [['rechecked', '其中复查'], ['dropped', '读取失败'], ['deferred', '待核对']]
          : [['failed', '失败'], ['filtered', '过滤'], ['model_pages', '模型提炼']])]
        .map(([key, label]) => label + ' ' + esc(s[key] || 0)).join('　') + '</div>' : '';
    return '<article class="sheet source-observation"><div class="desk-heading"><h3>' + sourceAnchor(s.url, s.name) + '</h3>'
      + '<span class="period ' + (s.state === 'ok' ? 'active-period' : (s.state ? 'revision' : '')) + '">'
      + esc(trafficLabels[s.state] || '尚未检查') + '</span></div>'
      + (s.note ? '<p class="muted small">' + esc(s.note) + '</p>' : '') + metrics
      + (s.message ? '<p class="weak small">' + esc(s.message) + '</p>' : '') + '</article>';
  };
  const active = data.filter(s => s.state !== 'paused');
  const paused = data.filter(s => s.state === 'paused');
  const seen = active.filter(s => !!s.checked_at);
  const failures = seen.filter(s => ['partial', 'blocked', 'no_links', 'failed'].includes(s.state));
  return '<div class="source-intro"><span>' + icon('i-link') + active.length + ' 个启用入口</span><span>本机已检查 '
    + seen.length + ' 个</span><span>已停用 ' + paused.length + ' 个</span>'
    + (failures.length ? '<span class="weak">' + failures.length + ' 个需要关注</span>' : '') + '</div>'
    + '<div class="source-grid">' + active.map(notes).join('') + '</div>'
    + (paused.length ? '<details class="references muted"><summary>已停用的来源 · ' + paused.length
      + ' 个，已排除在采集与检索之外</summary><div class="source-grid">' + paused.map(notes).join('')
      + '</div></details>' : '');
}

function reviewButtons(item, allowKeep) {
  const target = ' data-id="' + Number(item.id) + '" data-kind="' + (item.kind === 'document' ? 'document' : 'fact')
    + '" data-digest="' + esc(item.digest) + '"';
  return '<div class="action-strip">' + (allowKeep ? '<button data-decision="keep"' + target + '>'
    + icon('i-check') + '本地已核对</button>' : '')
    + '<button data-decision="isolate" class="ghost danger"' + target + '>停用此条</button></div>';
}

function renderReview(items) {
  if (!items.length) return emptyState('i-check', '没有待处理的记录', '新发现的分歧、待核对摘要会出现在这里。');
  return '<p class="muted">先查看原始出处再确认。停用会将记录移出检索，操作前会自动备份。</p>'
    + items.map(item => '<article class="sheet review-item"><div class="eyeline">' + esc(item.reason
      || (item.status === 'conflict' ? '同一字段存在分歧' : item.tags || '待核对')) + '</div>'
      + '<h3>' + esc(item.title) + '</h3><p class="excerpt">' + esc(item.answer) + '</p>'
      + sourceAnchor(item.url) + reviewButtons(item, true)
      + (item.other || []).map(r => '<div class="alternative"><strong>当前采纳的条目</strong><p>'
        + esc(r.answer) + '</p>' + sourceAnchor(r.url) + reviewButtons(r, false) + '</div>').join('') + '</article>').join('');
}

function renderBackups(items, retention) {
  const limits = retention ? '自动快照最多保留最近 ' + Number(retention.count) + ' 份、合计 '
    + Math.round(retention.bytes / 1048576) + ' MB。始终保留最新一份。手动快照需自行删除。' : '';
  return '<p class="muted">快照保存在本机，含资料、收藏、补查队列和更新日志。恢复前可查看差异。'
    + limits + '</p>'
    + (items.length ? items.map(s => '<article class="sheet backup-row"><div class="desk-heading"><h3>'
      + (s.automatic ? '自动 · ' : '手动 · ') + esc(s.reason)
      + '</h3><div class="action-strip"><button data-restore="' + esc(s.id) + '">预览恢复</button>'
      + '<button class="danger" data-delete-snapshot="' + esc(s.id) + '">删除</button></div></div>'
      + '<p>' + esc(localTimestamp(s.created)) + '　·　' + esc(s.edition || '早期版本') + '　·　'
      + esc(s.stats.facts) + ' 条有效事实　·　' + (s.bytes / 1048576).toFixed(2) + ' MB</p>'
      + '<details class="muted small"><summary>校验信息</summary><code>' + esc(s.id) + '</code>'
      + '<p>SHA-256　' + esc(s.sha256) + '</p></details></article>').join('')
      : emptyState('i-db', '尚未创建快照', '可随时点击右上角的新建快照。'));
}

function displayLibrary(data) {
  if (data.pending || (LIB_DATA && LIB_DATA.changes?.[0]?.at !== data.changes?.[0]?.at)) lastCheck = null;
  LIB_DATA = data;
  $('library-pin').hidden = !data.pending;
  $('tab-kb').setAttribute('aria-label', data.pending ? '资料维护，有待确认的预览' : '资料维护');
  const queue = [...data.review, ...data.document_review];
  $('review-count').textContent = queue.length || '';
  ['check-pack', 'check-builtin', 'check-official'].forEach(id => {
    $(id).disabled = !!data.pending || data.checking || libraryBusy;
  });
  renderLibraryTotals(data);
  $('library-preview').innerHTML = renderProposal(data.pending || lastCheck);
  $('library-history').innerHTML = renderHistory(data.changes);
  if (LIB_VIEW === 'health') $('library-health').innerHTML = renderHealth(data.health);
  if (LIB_VIEW === 'review') $('library-review').innerHTML = renderReview(queue);
  if (LIB_VIEW === 'backups') $('library-backups').innerHTML = renderBackups(data.snapshots, data.retention);
}

async function refreshLibrary() {
  const seq = ++libraryTicket;
  try {
    const data = await api('/api/library');
    if (seq === libraryTicket) displayLibrary(data);
  } catch (error) {
    if (seq === libraryTicket) libraryNote(describeError(error), true);
  }
}

function selectLibrary(view) {
  LIB_VIEW = view;
  document.querySelectorAll('#library-nav button').forEach(b => b.setAttribute('aria-pressed', b.dataset.view === view));
  document.querySelectorAll('[data-library]').forEach(el => { el.hidden = el.dataset.library !== view; });
  $('panel-kb').scrollTop = 0;
}

function openLibrary(view) {
  selectLibrary(view);
  if (!libraryBusy) libraryNote('');
  if (view === 'browse') { loadStats(); loadFacts(); loadDocuments(); }
  refreshLibrary();
}

async function libraryTask(message, task) {
  if (libraryBusy) return;
  libraryBusy = true;
  libraryNote(message);
  $('panel-kb').setAttribute('aria-busy', 'true');
  let success = false;
  try {
    const result = await task();
    libraryNote(result);
    success = true;
  } catch (error) {
    libraryNote(describeError(error), true);
    toast(describeError(error), 'error');
  } finally {
    libraryBusy = false;
    $('panel-kb').removeAttribute('aria-busy');
    await refreshLibrary();
  }
  return success;
}

async function previewLibrary(mode, payload) {
  if (libraryBusy) return;
  selectLibrary('manage');
  lastCheck = null;
  const checking = mode === 'official' || mode === 'sources';
  const ok = await libraryTask(checking ? '正在检查来源，完成后可预览差异…' : '正在副本中检查资料…', async () => {
    const file = mode === 'pack';
    const result = await api('/api/library/' + (file ? 'import' : 'preview'),
      {method: 'POST', body: file ? payload : {...payload, mode}});
    if (!result.token) lastCheck = result;
    return result.token ? '预览已就绪，当前资料尚未改动。' : '';
  });
  if (ok && LIB_VIEW === 'manage' && $('panel-kb').classList.contains('active')) {
    $('library-preview').scrollIntoView({block: 'nearest'});
  }
}

async function submitProposal(action) {
  const state = LIB_DATA?.pending;
  if (!state) return;
  const apply = action === 'commit';
  if (apply && state.mode === 'restore' && !confirm('将资料和主题恢复到所选快照，保留当前收藏。会先备份，继续吗？')) return;
  await libraryTask(apply ? '正在备份并应用变更…' : '正在取消预览…', async () => {
    await api('/api/library/' + action, {method: 'POST', body: {token: state.token}});
    lastCheck = null;
    if (apply) {
      resetPackSelection();
      await Promise.all([loadState(), loadPlayer(), renderStarterAsks()]);
    }
    $('panel-kb').scrollTop = 0;
    return apply ? '已保存变更。可从「快照与恢复」回到操作前。' : '预览已取消。';
  });
}

async function submitReview(d) {
  const question = d.decision === 'keep' ? '已经逐项核对原文，确认在本机采纳这条资料吗？'
    : '从检索中停用这条资料吗？原记录和操作前快照都会保留。';
  if (!confirm(question)) return;
  await libraryTask('正在保存复核结果…', async () => {
    await api('/api/library/review/' + Number(d.id), {method: 'POST', body: {
      decision: d.decision, kind: d.kind, digest: d.digest,
    }});
    lastCheck = null;
    await Promise.all([loadState(), loadPlayer(), renderStarterAsks()]);
    return '已在本机记录本次复核。';
  });
}

function fillOfficialMode(settings) {
  const mode = settings.official_sync ? 'auto' : settings.official_watch ? 'preview' : 'off';
  document.querySelectorAll('[data-notices]').forEach(el =>
    el.setAttribute('aria-pressed', String(el.dataset.notices === mode)));
  $('official-hours').value = settings.official_hours || 6;
  $('official-cadence').hidden = mode !== 'auto';
  $('official-help').textContent = {
    auto: '应用运行时自动保存新公告，更新首页、问答和时间线。断网时继续使用上次保存的资料。',
    preview: '沿用主题更新的检查间隔。新内容先放入「资料维护」，确认后才保存。',
    off: '只在点「立即同步」时联网一次，将符合条件的公告保存到本机。'
  }[mode];
}

function renderOfficialState(sync) {
  const info = APP_STATE?.notice_freshness;
  const preview = info?.last_preview;
  const warning = !sync.preview && ['failed', 'partial'].includes(preview || sync.state);
  const name = sync.running ? '同步中' : sync.blocked && sync.enabled ? '待确认'
    : warning ? '检查未完成' : sync.enabled ? '自动跟进' : sync.preview ? '仅预览' : '跟进官网';
  $('official-badge').textContent = name;
  $('official-shortcut').classList.toggle('is-weak', warning && !sync.running);
  $('official-shortcut').setAttribute('aria-label', '国服公告 · ' + name + '，打开联网更新');
  const btn = $('official-now');
  btn.disabled = !!(sync.running || sync.blocked || APP_STATE?.update?.running);
  setButton(btn, sync.running ? '正在同步' : sync.preview ? '检查预览' : '立即同步', 'i-refresh', btn.disabled);
  const label = sync.running ? '正在读取国服官网，可以继续查阅本机资料。'
    : sync.blocked ? '请先到「资料维护」确认或取消已有预览。'
    : sync.preview ? '定期检查只生成预览，不会自动入库。'
    : preview ? ({ok:'已核对近期官网公告', partial:'本次仅核对了部分公告', failed:'官网检查未完成',
      pending:'尚有公告变更未入库'})[preview] || '请检查公告收录情况'
    : sync.message || (sync.enabled ? '已开启，将在后台检查。' : '未开启后台跟进');
  $('official-result').textContent = label;
  $('official-result').classList.toggle('weak', warning && !sync.running && !sync.preview);
  const stamp = info ? (info.last_success ? '上次完整核对 ' + info.last_success + '（北京时间）' : '暂无完整核对记录')
    : sync.success_at ? '上次成功 ' + localTimestamp(sync.success_at * 1000)
    : sync.checked_at ? '上次尝试 ' + localTimestamp(sync.checked_at * 1000) : '';
  $('official-last').textContent = stamp;
  const review = $('notice-review');
  review.hidden = !info;
  if (info) {
    review.classList.toggle('is-stale', info.stale);
    const limit = '超过 ' + info.hours + ' 小时未核对';
    review.textContent = (info.stale ? info.message : '已核对国服官网。')
      + (info.reason?.includes(limit) ? '' : limit + '会显示提醒。') + '离线时可继续查阅本机资料。';
  }
  $('official-shortcut').title = [info?.message, label, stamp, '打开联网更新'].filter(Boolean).join(' · ');
}

function bindOfficial() {
  $('chat-log').addEventListener('click', e => {
    if (e.target.closest('[data-open-sync]')) $('official-shortcut').click();
  });
  $('official-shortcut').addEventListener('click', () => {
    switchTab('update', true);
    $('panel-update').scrollTop = 0;
    $('official-modes').querySelector('[aria-pressed="true"]')?.focus();
  });
  $('official-now').addEventListener('click', async () => {
    if (CURRENT_CONFIG?.auto_update?.official_watch) {
      switchTab('kb');
      selectLibrary('manage');
      return previewLibrary('official');
    }
    $('official-now').disabled = true;
    try {
      const sync = await api('/api/library/official-sync', {method:'POST'});
      APP_STATE.official_sync = sync;
      renderOfficialState(sync);
    } catch (error) {
      toast(describeError(error), 'error');
      $('official-now').disabled = false;
      loadState();
    }
  });
  const modes = Array.from(document.querySelectorAll('[data-notices]'));
  modes.forEach(btn => btn.addEventListener('click', async () => {
    const mode = btn.dataset.notices;
    if (btn.getAttribute('aria-pressed') === 'true') return;
    modes.forEach(el => { el.disabled = true; });
    try {
      await saveConfig({auto_update:{official_sync:mode === 'auto', official_watch:mode === 'preview'}},
        mode === 'auto' ? '已开启自动跟进' : mode === 'preview' ? '新公告将先生成预览' : '已改为手动同步');
    } finally {
      modes.forEach(el => { el.disabled = false; });
    }
  }));
  $('official-hours').addEventListener('change', async event => {
    const input = event.target;
    const hours = Number(input.value);
    if (!Number.isInteger(hours) || hours < 1 || hours > 168) {
      toast('请输入 1 到 168 之间的整数小时', 'error');
      input.value = CURRENT_CONFIG.auto_update.official_hours || 6;
      return;
    }
    if (!(await saveConfig({auto_update:{official_hours:hours}}, '官网检查间隔已保存'))) {
      input.value = CURRENT_CONFIG.auto_update.official_hours || 6;
    }
  });
}

function bindLibrary() {
  bindOfficial();
  $('check-official').addEventListener('click', () => previewLibrary('official'));
  $('check-builtin').addEventListener('click', () => previewLibrary('builtin'));
  $('check-pack').addEventListener('click', () => $('pack-file').click());
  $('pack-file').addEventListener('change', e => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    if (file.size > 8388608) { libraryNote('单次导入请控制在 8 MB 以内', true); return; }
    previewLibrary('pack', file);
  });
  $('snapshot-new').addEventListener('click', () => libraryTask('正在备份当前资料…', async () => {
    await api('/api/library/snapshots', {method: 'POST'});
    selectLibrary('backups');
    return '快照已保存在本机。';
  }));
  $('app').addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    const d = b.dataset;
    if (d.view) openLibrary(d.view);
    if (d.go) { if (d.go === 'kb') LIB_VIEW = 'manage'; switchTab(d.go, true); }
    if (d.restore) previewLibrary('restore', {snapshot: d.restore});
    if (d.deleteSnapshot && confirm('永久删除这份本机快照？当前资料库不受影响。')) {
      libraryTask('正在删除快照…', async () => {
        await api('/api/library/snapshots/' + encodeURIComponent(d.deleteSnapshot), {method: 'DELETE'});
        return '已删除快照。';
      });
    }
    if (d.proposal) submitProposal(d.proposal);
    if (d.decision) submitReview(d);
    if (d.totals && LIB_DATA) {
      const item = LIB_DATA.changes[0];
      document.querySelectorAll('[data-totals]').forEach(el => el.setAttribute('aria-pressed', el === b));
      $('library-summary').querySelector('[data-library-counts]').innerHTML =
        countLine(item[d.totals], d.totals === 'before' ? null : item.before);
    }
  });
  $('topic-model').addEventListener('change', async () => {
    const value = $('topic-model').checked;
    if (!(await saveConfig({auto_update: {extract_with_model: value}}, '已更新联网偏好'))) $('topic-model').checked = !value;
  });
}

async function refreshNotices() {
  const previous = APP_STATE;
  await loadState('low');
  if (!APP_STATE) return;
  if (APP_STATE.library_pending && !previous?.library_pending) {
    toast('有新的资料预览，请到资料维护中确认。');
    if ($('panel-kb').classList.contains('active')) refreshLibrary();
  }
  const end = APP_STATE.update?.last_finished;
  const sync = APP_STATE.official_sync;
  // 另一处的状态请求可能先收到了同步结果，首页数据要和已渲染的版本比较。
  const changed = sync?.added || sync?.revised || sync?.schedules;
  const received = sync?.checked_at && (sync.checked_at !== previous?.official_sync?.checked_at ||
    (changed && PLAYER && sync.checked_at > (PLAYER.sync_checked || 0)));
  if (received && changed) toast('官网资料已更新，' + sync.message);
  if ((received && changed) || (end && end !== previous?.update?.last_finished)) {
    await loadPlayer();
    renderStarterAsks();
    if ($('panel-kb').classList.contains('active')) openLibrary(LIB_VIEW);
  } else if (received && $('panel-kb').classList.contains('active')) {
    refreshLibrary();
  } else if (PLAYER) {
    // 常开窗口只在跨日与跨排期边界时重绘，保留用户正在展开的内容。
    const now = new Date(Date.now() + 8 * 3600000).toISOString().slice(0,16).replace('T',' ');
    const then = PLAYER.now.slice(0,16).replace('T',' ');
    if (then.slice(0,10) !== now.slice(0,10) || PLAYER.events.some(e =>
      [e.start, e.end].some(value => value && (then < value) !== (now < value)))) await loadPlayer();
  }
}
