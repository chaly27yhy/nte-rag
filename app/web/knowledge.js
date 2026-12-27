'use strict';

/* ------------------------------------------------------------------ */
/* 知识库                                                              */
/* ------------------------------------------------------------------ */

/** 知识库页的能力数字。走 latestOnly 是防竞态：切页/连点刷新时只认最后一次结果。 */
function loadStats(priority) {
  return latestOnly('kb-stats', () => api('/api/kb/stats'), (error) => toast('读取统计失败：' + describeError(error), 'error'), {
    priority: priority,
    paint: (stats) => {
      $('kb-freshness').textContent = stats.latest_notice_date
        ? '已收录的国服官网资讯中，最近一篇发布于 ' + stats.latest_notice_date + '。实际开放时间请核对正式公告。'
        : '暂无带发布日期的国服官网资讯。可在「自动更新」中抓取官网公告。';
      const items = [
        ['知识条目', stats.facts],
        ['冲突条目', stats.conflicts],
        ['已被取代', stats.superseded],
        ['原始资料', stats.documents],
        ['资料片段', stats.chunks],
        ['库体积(KB)', stats.db_size_kb],
        ['全文检索', stats.fts_enabled ? 'FTS5 已启用' : '降级 LIKE']
      ];
      $('kb-stats').innerHTML = items.map((pair) =>
        '<div class="stat"><div class="num">' + esc(pair[1]) + '</div><div class="lbl">' + esc(pair[0]) + '</div></div>').join('');
    }
  });
}

const kbPages = new Map();
const KB_PAGE_SIZE = 100;

const packSelection = new Map();
let selectingPack = false;

function packChoice(kind, row) {
  const id = kind + '-' + row.id;
  const checked = row.export_key && packSelection.get(id)?.key === row.export_key;
  const why = '仅支持来源明确、链接不含参数、字段符合格式的有效记录';
  return '<label class="pack-choice" title="' + (row.export_key ? '加入本次增量' : why) + '">'
    + '<input type="checkbox" data-pick="' + kind + '" value="' + Number(row.id)
    + '" aria-label="选择' + esc(row.title || row.url) + '"' + (checked ? ' checked' : '')
    + (row.export_key ? '' : ' disabled') + '>' + (row.export_key ? '选择' : '不可选') + '</label>';
}

function syncPackSelection() {
  $('pack-tools').classList.toggle('selecting', selectingPack);
  $('pack-start').setAttribute('aria-pressed', String(selectingPack));
  $('pack-start').textContent = selectingPack ? '取消选择' : '选择资料';
  $('pack-save').hidden = !selectingPack;
  $('pack-save').disabled = !packSelection.size;
  $('pack-note').textContent = selectingPack
    ? '已选 ' + packSelection.size + ' 条 · 可跨页勾选。仅限有效资料，来源链接须公开且不带参数。'
    : '将选中的资料带到另一台电脑，在「更新预览」导入。请先核对正文与使用许可。';
}

function saveJson(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

function resetPackSelection() {
  selectingPack = false;
  packSelection.clear();
  document.querySelectorAll('[data-pick]:checked').forEach(input => { input.checked = false; });
  syncPackSelection();
}

function bindPackSelection() {
  $('pack-start').addEventListener('click', () => {
    if (selectingPack) return resetPackSelection();
    selectingPack = true;
    syncPackSelection();
  });
  ['doc', 'fact'].forEach(name => $(name + '-list').addEventListener('change', event => {
    const el = event.target.closest('[data-pick]');
    if (!el || !selectingPack) return;
    const kind = el.dataset.pick, id = Number(el.value);
    const row = kbPages.get(name)?.cache.get(id);
    if (el.checked && row?.export_key) {
      packSelection.set(kind + '-' + id, {kind, id, key: row.export_key, title: row.title});
    } else packSelection.delete(kind + '-' + id);
    syncPackSelection();
  }));
  $('pack-save').addEventListener('click', async () => {
    const items = [...packSelection.values()];
    if (!items.length) return;
    const summary = items.slice(0, 6).map(r => '· ' + r.title.slice(0, 64)).join('\n');
    if (!confirm('导出 ' + items.length + ' 条资料的内容与来源？\n' + summary
      + (items.length > 6 ? '\n……' : '') + '\n文件仅保存到本机。请勿分享私人内容或未经许可的正文。')) return;
    $('pack-save').disabled = true;
    try {
      const data = await api('/api/library/export', {method: 'POST',
        body: {selected: items.map(({kind, id, key}) => ({kind, id, key}))}});
      saveJson(new Blob([JSON.stringify(data)], {type: 'application/json'}), 'nte-rag-' + data.edition + '.json');
      toast('增量包已生成，请确认保存位置。', 'ok');
    } catch (error) {
      toast('导出失败：' + describeError(error), 'error');
    } finally {
      syncPackSelection();
    }
  });
}

function renderFact(fact) {
  const badges = sourceTag(fact.source_type)
    + (fact.status === 'conflict' ? '<span class="tag conflict">冲突</span>' : '')
    + (fact.status === 'revoked' ? '<span class="tag warn">已停用</span>' : '')
    + (fact.status === 'superseded' ? '<span class="tag">已被取代</span>' : '');
  return '<div class="item">'
    + '<div class="item-head"><div><div class="item-title">' + esc(fact.title) + '</div>'
    + '<div class="item-meta">' + esc([fact.topic || '未分类', fact.version, fact.effective_from, fact.basis,
      '参考分 ' + (fact.confidence || 0).toFixed(2), fmtTime(fact.updated_at)].filter(Boolean).join(' · ')) + badges + '</div></div>'
    + '<div class="item-actions">' + packChoice('fact', fact) + (fact.status === 'active' ? '<button data-edit-fact="' + Number(fact.id) + '">编辑</button>' : '')
    + '<button data-del-fact="' + fact.id + '" data-reading="' + esc(fact.reading) + '" class="danger">删除</button></div></div>'
    + '<div class="item-body">' + esc(fact.answer) + '</div>'
    + (fact.source_url ? '<div class="item-meta">' + sourceAnchor(fact.source_url)
      + (fact.supporting_urls || []).map(url => sourceAnchor(url, '交叉依据 · ' + shortUrl(url))).join('') + '</div>' : '')
    + '</div>';
}

function renderDocument(doc) {
  return '<div class="item">'
      + '<div class="item-head"><div><div class="item-title">' + esc(doc.title || doc.url) + '</div>'
      + '<div class="item-meta">' + sourceTag(doc.source_type) + ' · ' + (doc.chunk_count || 0) + ' 段'
      + (doc.published_at ? ' · 发布于 ' + esc(doc.published_at) : '') + ' · 更新于 ' + esc(fmtTime(doc.updated_at))
      + (doc.status === 'revoked' ? ' · 已停用' : '') + '</div></div>'
      + '<div class="item-actions">' + packChoice('document', doc) + '<button data-del-doc="' + doc.id + '" data-reading="' + esc(doc.reading) + '" class="danger">删除</button></div></div>'
      + '<div class="item-meta">' + linkOrText(doc.url, esc(String(doc.url).slice(0, 100))) + '</div>'
      + '<details class="references" data-chunks="' + Number(doc.id) + '"><summary>查看本地正文</summary><div></div></details>'
      + '</div>';
}

const FACT_FIELDS = ['title', 'tags', 'answer', 'topic', 'url'];
let editingFact = null;
let factEditSeq = 0;

function editFact(fact) {
  ++factEditSeq;
  $('fact-save').disabled = false;
  editingFact = fact || null;
  $('editor-title').textContent = fact ? '编辑条目' : '手动添加';
  for (const key of FACT_FIELDS) {
    $('fact-' + key).value = fact ? (fact[key === 'url' ? 'source_url' : key] || '') : '';
  }
  $('fact-editor').classList.remove('hidden');
  $('fact-editor').scrollIntoView({block:'center'});
  $('fact-title').focus({preventScroll:true});
}

function closeFactEditor() {
  ++factEditSeq;
  editingFact = null;
  $('fact-save').disabled = false;
  for (const key of FACT_FIELDS) $('fact-' + key).value = '';
  $('fact-editor').classList.add('hidden');
}

async function saveFactDraft() {
  const button = $('fact-save');
  if (button.disabled) return;
  const seq = factEditSeq;
  const entry = editingFact;
  const draft = Object.fromEntries(FACT_FIELDS.map(key => [key, $('fact-' + key).value]));
  const body = { title: draft.title.trim(), answer: draft.answer.trim(), topic: draft.topic.trim(),
    tags: draft.tags.trim(), source_url: draft.url.trim() };
  if (!body.title || !body.answer) { toast('标题与内容都不能为空', 'error'); return; }
  button.disabled = true;
  try {
    const saved = entry
      ? await api('/api/kb/facts/' + entry.id, {method:'PUT', body: {...body, updated_at:entry.updated_at, reading:entry.reading}})
      : await api('/api/kb/facts', {method:'POST', body});
    if (seq === factEditSeq) {
      if (FACT_FIELDS.every(key => $('fact-' + key).value === draft[key])) {
        closeFactEditor();
        toast(entry ? '已保存。可从快照恢复编辑前记录。' : '已添加', 'ok');
      } else {
        // 保存期间继续输入时，下一次应更新刚保存的版本，避免重复添加或撞上自己的旧指纹。
        editingFact = {id: saved.id, reading: saved.reading, updated_at: saved.updated_at};
        $('editor-title').textContent = '编辑条目';
        toast('已保存上次提交的内容，后续修改仍在草稿中');
      }
    }
  } catch (error) {
    toast('保存失败：' + describeError(error), 'error');
    return;
  } finally {
    if (seq === factEditSeq) button.disabled = false;
  }
  loadFacts(); loadStats(); loadPlayer(); refreshLibrary();
}

async function revealDocument(section) {
  if (!section.open || section.dataset.loaded) return;
  const output = section.querySelector('div');
  section.dataset.loaded = '1';
  output.textContent = '正在读取…';
  try {
    const data = await api('/api/kb/documents/' + Number(section.dataset.chunks) + '/chunks');
    output.innerHTML = data.items.map(chunk => '<p class="excerpt">' + esc(chunk.text) + '</p>').join('')
      || '<p class="muted">没有可显示的正文。</p>';
  } catch (error) {
    delete section.dataset.loaded;
    output.textContent = describeError(error);
  }
}

function loadKbPage(kind, resource, filters, render, append) {
  const list = $(kind + '-list');
  const more = $(kind + '-more');
  const count = $(kind + '-count');
  const query = new URLSearchParams(filters);
  const signature = query.toString();
  const previous = kbPages.get(kind);
  const extend = append === true && previous && previous.signature === signature;
  const offset = extend ? previous.shown : 0;
  query.set('offset', offset);
  query.set('limit', KB_PAGE_SIZE);
  return latestOnly('kb-' + resource, async isStale => {
    more.disabled = true;
    try {
      const data = await api('/api/kb/' + resource + '?' + query);
      if (isStale()) return;
      // 更新任务可能改变分页边界。遇到计数变化或重复行，回到同一查询的第一页。
      if (extend && (previous.total !== data.total || data.items.some(row => previous.ids.has(row.id)))) {
        return loadKbPage(kind, resource, filters, render, false);
      }
      if (!extend) list.replaceChildren();
      const ids = extend ? previous.ids : new Set();
      const cache = extend ? previous.cache : new Map();
      if (data.items.length) {
        list.insertAdjacentHTML('beforeend', data.items.map(render).join(''));
        data.items.forEach(row => { ids.add(row.id); cache.set(row.id, row); });
      } else if (!extend) {
        const filtered = Object.values(filters).some(Boolean);
        list.innerHTML = filtered
          ? emptyState('i-search', '没有匹配的记录', '换个关键词，或清除筛选后再试。')
          : emptyState('i-db', '暂无记录', '添加资料或运行一次更新后即可在这里查看。');
      }
      kbPages.set(kind, { signature, ids, cache, shown: ids.size, total: data.total });
      count.textContent = '已显示 ' + ids.size + ' / ' + data.total + ' 条';
      if (ids.size >= data.total && document.activeElement === more) count.focus();
      more.classList.toggle('hidden', ids.size >= data.total);
    } finally {
      if (!isStale()) more.disabled = false;
    }
  }, error => toast('读取知识库失败：' + describeError(error), 'error'));
}

function loadFacts(append) {
  return loadKbPage('fact', 'facts', { keyword: $('fact-search').value.trim(), status: $('fact-status').value }, renderFact, append);
}

function loadDocuments(append) {
  return loadKbPage('doc', 'documents', { keyword: $('doc-search').value.trim() }, renderDocument, append);
}

/* 删除动作抽成函数：列表用事件委托调用（见 bindEvents），
   以前是渲染完逐行绑监听器。三处都带确认与失败提示。 */
async function deleteFact(id, reading) {
  if (!confirm('删除该条目？操作前会自动创建快照。')) return;
  try {
    await api('/api/kb/facts/' + encodeURIComponent(id) + '?reading=' + encodeURIComponent(reading), { method: 'DELETE' });
  } catch (error) {
    toast('删除失败：' + describeError(error), 'error');
    return;
  }
  toast('已删除', 'ok');
  loadFacts(); loadStats(); loadPlayer(); refreshLibrary();
}

async function deleteDocument(id, reading) {
  if (!confirm('删除该资料及其所有片段，并停用从正文自动提取的条目？操作前会自动创建快照。')) return;
  try {
    await api('/api/kb/documents/' + encodeURIComponent(id) + '?reading=' + encodeURIComponent(reading), { method: 'DELETE' });
  } catch (error) {
    toast('删除失败：' + describeError(error), 'error');
    return;
  }
  toast('已删除', 'ok');
  loadDocuments(); loadStats(); loadPlayer(); refreshLibrary();
}

async function deleteTopic(topic) {
  // 删掉就没了，不能靠误点：先确认；失败要说出来。
  if (!confirm('确定要从「更新主题」里删掉「' + topic + '」吗？')) return;
  try {
    await api('/api/topics?topic=' + encodeURIComponent(topic), { method: 'DELETE' });
  } catch (error) {
    toast('删除失败：' + describeError(error), 'error');
    return;
  }
  toast('已删除主题：' + topic, 'ok');
  loadTopics();
}

/**
 * 导出知识库。
 * 原实现是 `window.open('/api/kb/export', '_blank')`：没有失败处理，
 * 弹窗被拦截或服务端 4xx/5xx 时用户看到的是一片空白，以为导出成功了。
 * 改成先 fetch 拿到响应，再决定是下载还是报错。
 */
async function exportKnowledgeBase() {
  const button = $('kb-export');
  setButton(button, '导出中…', 'i-refresh', true);
  try {
    const response = await fetch('/api/kb/export');
    if (!response.ok) {
      let detail = 'HTTP ' + response.status;
      try {
        const text = await response.text();
        const parsed = JSON.parse(text);
        if (parsed && typeof parsed.detail === 'string') detail = parsed.detail;
      } catch (error) { /* 不是 JSON：保留状态码 */ }
      throw new Error(detail);
    }
    saveJson(await response.blob(), 'nte-rag-knowledge-' + new Date().toISOString().slice(0, 10) + '.json');
    toast('查阅版已生成，请确认保存位置。', 'ok');
  } catch (error) {
    toast('导出失败：' + describeError(error), 'error');
  } finally {
    setButton(button, '导出查阅版 JSON', 'i-download', false);
  }
}

/* ------------------------------------------------------------------ */
/* 自动更新                                                            */
/* ------------------------------------------------------------------ */

function loadUpdateStatus(priority) {
  return latestOnly('update-status', () => api('/api/update/status'), undefined, {
    priority: priority,
    paint: (status) => {
      updatePollErrors = 0;
      updateErrorShown = false;
      // 数字口径与后端一致：取到正文 / 新页面 / 内容未变 / 按规则跳过分开算。
      // 以前只有一个「抓取 N 页」，用户看到「抓取 17 页却新增 0 条」会以为更新没起作用。
      const s = status.summary || {};
      let summary = '尚未运行';
      if (s.finished_at) {
        const parts = [];
        if (s.fetched === undefined || s.fetched === null) {
          // 万一这个字段没带上，退回老口径显示，别显示成「取到正文 0 页」
          parts.push('抓取 ' + (s.pages || 0) + ' 页');
        } else {
          parts.push('取到正文 ' + s.fetched + ' 页', '新页面 ' + (s.pages || 0) + ' 页');
          if (s.skipped) parts.push('内容未变 ' + s.skipped + ' 页');
          if (s.skipped_by_policy) parts.push('按规则跳过 ' + s.skipped_by_policy + ' 页');
        }
        parts.push('新增条目 ' + (s.facts_added || 0));
        if (s.failed) parts.push('抓取失败 ' + s.failed + ' 页');
        if (s.filtered) parts.push('质量过滤 ' + s.filtered + ' 页');
        if (s.extraction_failed) parts.push('条目抽取失败 ' + s.extraction_failed + ' 页');
        if (s.extraction_paused) parts.push('暂停模型补抽 ' + s.extraction_paused + ' 页');
        if (s.retries_scheduled) parts.push('等待重试 ' + s.retries_scheduled + ' 个主题');
        if (s.error_count) parts.push('错误 ' + s.error_count);
        summary = '上次完成：' + fmtTime(s.finished_at) + '｜' + parts.join('｜');
      }
      $('update-summary').textContent = (status.running ? '正在运行：' + (status.current_topic || '准备中') + '　' : '')
        + summary + '　|　' + (status.enabled === false ? '定时主题搜索已关闭' : '下次主题搜索　' + (status.next_check_hint || '—'));
      $('update-log').textContent = (status.progress || []).map((line) => line.time + '  ' + line.message).join('\n') || '（暂无日志）';
      setButton($('update-run'), status.running ? '更新中…' : '搜索主题', status.running ? 'i-refresh' : 'i-play',
        !!(status.running || APP_STATE?.official_sync?.running || APP_STATE?.library_pending));
      if (updateWasRunning && !status.running) {
        // 刚跑完一轮：知识库里可能多了新公告，推荐问题的版本号要跟着更新。
        // 要用 status 里带回的进度行判断「真的跑过」，不能只看上一次采样：
        // 一轮很快结束时，两次轮询之间就完成了，那一次采样永远等不到。
        const finished = status.progress || [];
        const ran = finished.some((line) => /完成|收尾|错误/.test(String(line.message || '')));
        if (ran) { renderStarterAsks(); loadStats(); }
      }
      updateWasRunning = !!status.running;
    },
    onError: (error) => {
      // 原来这里是「静默处理」：服务挂掉时更新页一直显示旧数字，
      // 用户以为还在跑。连续失败到第 3 次才提示一次，之后不再重复刷屏。
      updatePollErrors += 1;
      if (updatePollErrors >= 3 && !updateErrorShown) {
        updateErrorShown = true;
        toast('读取更新状态失败：' + describeError(error), 'error');
      }
    }
  });
}

async function deleteQueuedTopic(id) {
  if (!confirm('移除此补查任务和它的重试记录？同名的手动更新主题会保留。')) return;
  try {
    await api('/api/topics/queue/' + encodeURIComponent(id), { method: 'DELETE' });
    toast('已移除补查任务', 'ok');
    await loadTopics();
  } catch (error) {
    toast('移除补查任务失败：' + describeError(error), 'error');
  }
}

function loadTopics() {
  return latestOnly('topics', async (isStale) => {
    const data = await api('/api/topics');
    if (isStale()) return;
    $('topic-chips').innerHTML = (data.configured || []).map((topic) =>
      '<span class="chip">' + esc(topic) + '<button data-del-topic="' + esc(topic) + '">✕</button></span>').join('')
      || '<span class="muted small">还没有配置主题</span>';
    const queue = data.queue || [];
    $('topic-queue').innerHTML = queue.length
      ? queue.map((row) => '<div class="item"><div class="item-head"><div class="item-title">' + esc(row.topic) + '</div>'
        + '<button type="button" class="ghost danger" data-del-queued-topic="' + esc(row.id)
        + '" aria-label="移除补查任务 ' + esc(row.topic) + '">删除</button></div>'
        + '<div class="item-meta">来源 ' + esc(row.origin) + ' · 命中 ' + (row.hits || 0) + ' 次'
        + (row.extraction_paused ? ' · 待恢复模型后补抽'
          : row.last_run ? ' · 上次 ' + esc(fmtTime(row.last_run)) : ' · 待处理') + '</div></div>').join('')
      : emptyState('i-clock', '没有等待处理的主题', '答不上来的问题会自动进到这里排队。');
  }, (error) => toast('读取主题失败：' + describeError(error), 'error'));
}

function loadSources() {
  return latestOnly('sources', async (isStale) => {
    const data = await api('/api/sources');
    if (isStale()) return;
    const builtin = data.builtin || [];
    $('source-list').innerHTML = builtin.length ? builtin.map((source) => {
      return '<div class="item"><div class="item-head"><div>'
        + '<label class="switch"><input type="checkbox" data-source="' + esc(source.id) + '"'
        + (source.paused_reason ? ' disabled' : (['official_news', 'official_broad'].includes(source.id) ? ' checked' : '')) + ' />'
        + '<span class="item-title">' + esc(source.name) + '</span>' + sourceTag(source.source_type)
        + sourceBadges(source) + '</label>'
        + '<div class="item-meta">' + esc(source.note || '') + '</div>'
        + '<div class="item-meta">' + linkOrText(source.url, icon('i-link') + esc(source.url.slice(0, 90))) + '</div>'
        + '</div></div></div>';
    }).join('') : emptyState('i-plug', '没有可用的内置数据源', '可以用「更新主题」的关键词联网补充资料。');
  }, (error) => toast('读取数据源失败：' + describeError(error), 'error'));
}

/** 把抓取报告翻译成一句人话（表格数值、质量过滤、抓取失败都要说出来，否则用户以为一切正常） */
function describeReport(report) {
  const data = report || {};
  const parts = ['抓取 ' + (data.pages || 0) + ' 页', '新增条目 ' + (data.facts_added || 0) + ' 条'];
  if (data.table_facts_added) parts.push('其中表格数值 ' + data.table_facts_added + ' 条');
  if (data.filtered) parts.push('质量过滤 ' + data.filtered);
  if (data.failed) parts.push('抓取失败 ' + data.failed);
  if (data.extraction_failed) parts.push('条目抽取失败 ' + data.extraction_failed);
  if (data.dropped) parts.push('抓取被跳过 ' + data.dropped);
  return parts.join('，');
}

/* ------------------------------------------------------------------ */
/* 推荐问题：每次打开都从知识库里随机抽（后端抽取，避免写死后过期）      */
/* ------------------------------------------------------------------ */

/** 兜底推荐问题（接口失败时用）；本身也随机取 3 条，避免每次都一样 */
const STARTER_FALLBACK = [
  { ask: '异环的全平台公测是什么时候开启的？', label: '公测时间' },
  { ask: '游戏里有哪些可操作角色？', label: '角色一览' },
  { ask: '异环支持哪些游戏平台？', label: '支持平台' },
  { ask: '弧盘是做什么用的？', label: '弧盘系统' },
  { ask: '卡带系统怎么用？', label: '卡带系统' },
  { ask: '异象和异能者分别是什么？', label: '核心设定' },
];
const STARTER_COUNT = 3;

function pickFallbackAsks(count) {
  const pool = STARTER_FALLBACK.slice();
  for (let i = pool.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    const tmp = pool[i]; pool[i] = pool[j]; pool[j] = tmp;
  }
  return pool.slice(0, count);
}

function paintStarterAsks(asks) {
  const box = $('starter-asks');
  if (!box) return;
  box.innerHTML = asks.map((item) =>
    '<button class="chip" data-ask="' + esc(item.ask) + '">' + esc(item.label) + '</button>').join('');
}

async function renderStarterAsks() {
  if (!$('starter-asks')) return;
  let asks = [];
  try {
    // 后端从整个知识库随机抽（含「最新版本」这类问题），每次结果都不同
    const data = await api('/api/kb/starter-asks?count=' + STARTER_COUNT);
    asks = (data.items || []).filter((item) => item && item.ask);
  } catch (error) {
    /* 接口不可用就用兜底问题，不打扰用户 */
  }
  if (asks.length < STARTER_COUNT) {
    const seen = {};
    asks.forEach((item) => { seen[item.ask] = true; });
    pickFallbackAsks(STARTER_FALLBACK.length).forEach((item) => {
      if (asks.length < STARTER_COUNT && !seen[item.ask]) { asks.push(item); seen[item.ask] = true; }
    });
  }
  paintStarterAsks(asks.slice(0, STARTER_COUNT));
}

async function runSourceIngest() {
  const ids = Array.from(document.querySelectorAll('[data-source]'))
    .filter((box) => box.checked).map((box) => box.dataset.source);
  if (!ids.length) { toast('请先勾选要抓取的数据源', 'error'); return; }
  const useModel = !!APP_STATE?.llm_ready && $('source-model').checked;
  if (useModel && !confirm('选中的网页将交给已配置的模型整理，可能产生费用。继续预览？')) return;
  $('source-model').checked = false;
  LIB_VIEW = 'manage';
  switchTab('kb');
  await previewLibrary('sources', {source_ids: ids, per_source_limit: numberValue('source-limit', 4), use_model: useModel});
}
