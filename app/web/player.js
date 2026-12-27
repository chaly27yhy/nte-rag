'use strict';

/* 首页、对比和时间线使用同一份当前库视图。切换分类和展开证据均在本机完成。 */
let PLAYER = null;
let playerSequence = 0;
let focusKey = '';
let comparisonGroup = 'roles';
const selections = {roles: ['娜娜莉', '小吱'], arcs: ['银河暂留', '最后一朵玫瑰']};

function knownEvents() {
  return PLAYER ? PLAYER.events : [];
}

function sourceAnchor(url, label) {
  return linkOrText(url, icon('i-link') + esc(label || shortUrl(url)), url);
}

function watchButton(term, label = true) {
  if (!term || term.length > 48) return '';
  const saved = PLAYER && PLAYER.watch.some(item => item.name === term);
  const title = (saved ? '取消收藏' : '收藏') + ' · ' + term;
  return '<button class="ghost bookmark" data-save="' + esc(term) + '" aria-pressed="' + !!saved
    + '" aria-label="' + esc(title) + '" title="' + esc(title) + '">' + icon('i-save')
    + (label ? (saved ? '已收藏' : '收藏') : '') + '</button>';
}

function articleLinks(item) {
  const aliases = Array.isArray(item.aliases) ? item.aliases : [];
  return sourceAnchor(item.url, item.original_title || item.title)
    + aliases.map(url => ' ' + sourceAnchor(url, '同文另一版')).join('');
}

function evidence(item) {
  return '<article class="evidence"><div class="eyeline">' + esc(item.published) + ' 发布　'
    + esc(item.ai ? (item.reviewed ? 'AI 摘要 · 本地已核对' : 'AI 摘要 · 待复核') : '官网资料') + '</div><b>' + articleLinks(item)
    + '</b><p>' + esc(item.text) + '</p></article>';
}

function featuredEvents() {
  if (Array.isArray(PLAYER?.home)) {
    const rows = new Map(knownEvents().map(e => [e.key, e]));
    return PLAYER.home.map(key => rows.get(key)).filter(e =>
      e?.feature && !['已截止', '已修订'].includes(e.state)).slice(0, 3);
  }
  return knownEvents().filter(e => e.feature && e.state !== '已修订')
    .sort((a, b) => b.published.localeCompare(a.published) || a.feature.order - b.feature.order)
    .filter((e, _, all) => e.version === all[0].version)
    .sort((a, b) => a.feature.order - b.feature.order).slice(0, 4);
}

function monthDay(value) {
  return value.slice(5, 10).replace('-', '.');
}

function newsHeadline(item) {
  if (!item.end || item.feature?.lead) return '<strong>' + esc(item.feature.lead) + '</strong> <em>' + esc(item.feature.unit) + '</em>';
  const [year, month, day] = item.end.slice(0, 10).split('-');
  return '<strong>' + esc(year + ' 年 ' + Number(month) + ' 月 ' + Number(day) + ' 日')
    + '</strong> <em>' + esc(item.end.substring(11)) + '</em>';
}

function newsTrack(item) {
  let points = item.feature.points;
  if (!points) {
    const active = item.state === '公告时段内';
    const today = [monthDay(PLAYER.now), '今天'];
    const start = [monthDay(item.start), item.condition || '开始'];
    const end = [monthDay(item.end), item.end.slice(11) + ' 截止'];
    points = active ? [start, today, end] : (item.state === '已截止' ? [start, end, today] : [today, start, end]);
  }
  return '<div class="event-track">' + points.map(([value, label]) =>
    '<span' + (label === '今天' ? ' aria-current="date"' : '') + '><b>' + esc(value)
    + '</b><i></i><small>' + esc(label) + '</small></span>').join('') + '</div>';
}

// 只有题目和公告都明确为同期结束的双角色时，才在封面上并列两位主角。
function featureQuestion(item) {
  const { question, note } = item.feature;
  const [a, b] = item.subjects || [];
  if (item.kind !== '卡池' || !a || !b || a === b || a.length + b.length > 6
      || !item.end || !question.startsWith(a) || !question.includes('结束')
      || !/(?:卡池|棋盘|」)同时结束(?:[，。]|$)/.test(note)
      || ![a, b].every(name => item.title?.includes(name) && note.includes(name))) return question;
  return a + '、' + b + '卡池何时结束？';
}

function updateLaunchBar(item) {
  const textEl = $('launch-bar-text');
  if (!textEl) return;
  if (!item) {
    textEl.textContent = '国服 · 本地资料速览';
    return;
  }
  const lead = item.end && !item.feature?.lead
    ? item.end.slice(0, 10).replace(/-/g, '.') + ' ' + item.end.slice(11) + ' 截止'
    : [item.feature?.lead, item.feature?.unit].filter(Boolean).join(' ');
  const prefix = item.version ? item.version + ' · ' : '';
  textEl.textContent = prefix + (item.feature?.label || item.title) + (lead ? ' · ' + lead : '');
}

function renderLaunch() {
  const list = featuredEvents();
  const item = list.find(e => e.key === focusKey) || list[0];
  $('edition-note').hidden = !item;
  updateLaunchBar(item);
  if (!item) {
    refreshScene('', []);
    const recent = knownEvents().find(e => e.published && e.state !== '已修订');
    $('today').innerHTML = '<div class="sheet intro"><div class="mini-label">国服 · 本地资料</div>'
      + '<h2>' + (recent ? '暂无可确认的近期排期' : '想查哪个角色或活动？') + '</h2>'
      + '<p>可以跟进官网公告，也可以直接用本机资料提问。</p>'
      + '<button data-open-sync>' + icon('i-refresh') + '查看官网同步</button>'
      + (recent ? '<details class="references"><summary>最近收录 · ' + esc(recent.published) + '</summary>'
        + evidence(recent) + '</details>' : '') + '</div>';
    return;
  }
  focusKey = item.key;
  const feature = item.feature;
  const other = knownEvents().find(e => e.key === feature.related_key);
  const primary = [item, other].filter(Boolean);
  const ai = primary.some(e => e.ai && !e.reviewed);
  const topic = ({卡池:'限定棋盘', 延期:'延迟通知', 补偿:'维护补偿', 维护:'维护计划', 开服:'开服确认'})[item.kind] || item.kind;
  const tag = (item.end ? ' · ' + item.state : '');
  const rate = item.kind === '补偿' && other?.kind === '延期'
    && other.text?.match(/每延迟\s*1\s*小时(?:将)?追加\s*(?:环石\s*[*×]?\s*(\d+)|(\d+)\s*环石)/);
  const note = feature.note + (rate ? ' 延期每小时追加 ' + (rate[1] || rate[2]) + ' 环石，最终金额待确认。' : '');
  const badges = new Map([['卡池', 'i-calendar'], ['活动', 'i-calendar'], ['延期', 'i-clock'],
    ['维护', 'i-clock'], ['开服', 'i-clock'], ['补偿', 'i-gift']]);
  // 狭窄窗口优先在角色名和问题之间换行，保留成对的书名号。
  const question = esc(featureQuestion(item)).replace(/^(.+)(卡池何时结束？)$/, '<span>$1</span><span>$2</span>');
  const description = esc(note).replace(/「[^「」]{1,10}」/g, '<span>$&</span>');
  $('today').innerHTML = '<div class="headline-grid"><article class="sheet feature theme-' + Number(feature.order) + '">'
    + '<svg class="skyline" viewBox="0 0 400 228" aria-hidden="true"><use href="#night-harbour"/></svg>'
    + '<div class="feature-body"><div class="mini-label"><i></i>国服官网 · ' + esc(topic + tag)
    + '</div><h2>' + question + '</h2><div class="headline">' + newsHeadline(item) + '</div>'
    + '<p class="feature-note">' + description + '</p></div>' + newsTrack(item)
    + '<div class="feature-foot"><details class="references"><summary>' + icon('i-book') + '查看公告依据 · '
    + new Set(primary.map(e => e.url)).size + ' 篇</summary>' + primary.map(evidence).join('') + '</details>'
    + watchButton(item.subjects[0] || item.kind, false) + '</div></article>'
    + '<aside class="sheet topics"><div class="desk-heading"><h3>' + (item.version ? '版本问答' : '公告速览')
    + '</h3><span class="version-no">' + esc(item.version || '国服') + '</span></div><div class="news-list">'
    + list.map(e => '<button data-kind="' + esc(e.kind) + '" data-focus="' + esc(e.key) + '" aria-pressed="' + (item.key === e.key) + '">'
      + '<span class="topic-icon">' + icon(badges.get(e.kind) || 'i-info') + '</span><span><b>' + esc(e.feature.label) + '</b>'
      + '<small>' + esc(e.feature.hint) + '</small></span></button>').join('') + '</div>'
    + '<button class="ghost to-stream" data-stream="' + esc(item.version) + '">查看时间线' + icon('i-play')
    + '</button></aside></div>';
  const source = ai ? '官网 AI 摘要，待人工复核' : primary.some(e => e.ai) ? 'AI 摘要，已核对'
    : item.derived ? '官网原文自动整理' : '国服官网公告';
  $('edition-summary').textContent = source + ' · 北京时间';
  $('edition-updates').hidden = !PLAYER.unread;
  $('edition-updates').textContent = PLAYER.unread ? '收藏有 ' + PLAYER.unread + ' 项更新' : '';
  refreshScene(item.kind, item.subjects || []);
}

/* 保留可复制的原文与引用编号。涉及对比或多问时不收起其余结论。 */
function answerPeriod(question, firstRow, citations) {
  if (!/(截止|几号结束|何时结束|到哪天|结束时间|什么时候结束|几点结束|持续到)/.test(question)) return '';
  const item = knownEvents().find(e => e.end && e.text && firstRow.includes(e.text)
    && e.state !== '已修订' && e.subjects.some(name => question.includes(name))
    && citations.some(c => c.url === e.url && c.index === 1));
  if (!item) return '';
  return '<div class="answer-period"><div class="eyeline">国服 · 北京时间 · ' + esc(item.state)
    + '</div><div class="headline">' + newsHeadline(item) + '</div></div>';
}

function noticeMessage(info) {
  if (!info?.stale) return '';
  const offlineOnly = info.reason === '本机尚未完整核对官网' && !APP_STATE?.official_sync?.enabled;
  return '<div class="answer-review' + (offlineOnly ? ' is-offline-note' : '') + '">' + icon('i-info')
    + '<span>' + esc(info.message)
    + '</span><button type="button" class="ghost" data-open-sync>联网更新</button></div>';
}

function presentAnswer(text, event, citations, question) {
  const markdown = part => renderMarkdown(part, citations);
  if (!event.degraded) return markdown(text);
  const offset = text.search(/^\*\*\[\d+\] /m);
  const direct = event.retrieval?.direct_answer;
  const label = '<div class="extract-flag">' + icon('i-file') + (direct ? '本地资料直查' : '本地资料摘录') + '</div>';
  if (offset === -1) return (direct ? label : '') + markdown(text);
  const heading = text.slice(0, offset).trim();
  const rows = text.slice(offset).split(/\n+(?=\*\*\[\d+\] )/);
  const multi = /(?:对比|区别|分别|比较|同时|以及|和|与|[?？].+\S)/.test(question || '');
  const visible = multi ? rows.length : 1;
  const render = raw => markdown(raw.replace(/\n来源：(\S+)\s*$/, (line, url) =>
    citations.some(c => c.url === url || c.source_url === url) ? '' : line));
  if (direct) return label + '<div class="direct-result">' + markdown(heading) + '</div>';
  if (event.retrieval?.notice_list) return label + '<div class="schedule-result">' + markdown(heading) + '</div>';
  const more = rows.slice(visible);
  const headingClass = event.retrieval?.notice_answer || event.retrieval?.notice_freshness?.stale
    ? 'answer-summary' : 'answer-alert';
  return label
    + (heading && heading !== '本地资料检索结果' ? '<div class="' + headingClass + '">' + markdown(heading) + '</div>' : '')
    + (multi ? '' : answerPeriod(question || '', rows[0], citations))
    + rows.slice(0, visible).map(render).join('')
    + (more.length ? '<details class="references more-results"><summary>其余 ' + more.length + ' 条摘录</summary>'
      + more.map(render).join('') + '</details>' : '');
}

const compareOrder = {
  roles: ['初始生命', '初始攻击', '初始防御', '异能', '战斗定位', '所属', '生日'],
  arcs: ['弧盘类型', '稀有度', '1阶效果', '2阶效果', '3阶效果', '4阶效果', '5阶效果',
    '版本复核', '80级弧盘面板', '满级攻击力', '研募途径', '变轨效果', '公测签到奖励'],
};

function canCompareNumbers(entries, field) {
  if (!/^初始(生命|攻击|防御)$/.test(field) || !entries.every(group => group.length === 1)) return false;
  const [a, b] = entries.map(group => group[0]);
  if ([a, b].some(e => e.status !== 'active' || !/^\d{1,8}$/.test(e.value))) return false;
  if (a.version !== b.version || a.date !== b.date) return false;
  if (a.version && b.version) return true;
  try { return a.method === b.method && new URL(a.url).hostname === new URL(b.url).hostname; }
  catch (_) { return false; }
}

/* 这是按名称生成的几何标记，不表示游戏稀有度、属性或排名。 */
function emblem(name) {
  const seed = Array.from(name).reduce((n, c) => (n * 31 + c.codePointAt(0)) % 997, 0);
  const symbols = ['M7 22 18 6l11 16-11 9Z M7 22l11-5 11 5M18 6v11',
    'M18 5 30 25H6Z M18 31 6 11h24Z', 'M6 18 18 5l12 13-12 13Z M10 18h16M18 10v16',
    'M18 4q1 13 14 14-13 1-14 14Q17 19 4 18 17 17 18 4Z M8 8l20 20M8 28 28 8'];
  return '<svg class="emblem" viewBox="0 0 36 36" fill="none" stroke="currentColor" aria-hidden="true">'
    + '<circle cx="18" cy="18" r="17" stroke-dasharray="9 3 2 4"/><path d="'
    + symbols[seed % symbols.length] + '" stroke-width="1.6"/></svg>';
}

function compareSelector(names, name, side) {
  return '<div class="candidate side-' + side + '">' + emblem(name) + '<select data-side="' + side
    + '" aria-label="' + (side ? '右侧' : '左侧') + (comparisonGroup === 'roles' ? '角色' : '弧盘') + '">'
    + names.map(value => '<option' + (name === value ? ' selected' : '') + ' value="' + esc(value) + '">'
      + esc(value) + '</option>').join('') + '</select>' + watchButton(name, false) + '</div>';
}

function fieldDisplay(values, index, field) {
  const items = values[index];
  if (!items.length) return '<span class="muted missing">暂无同口径数据</span>';
  if (canCompareNumbers(values, field)) {
    const n = Number(items[0].value);
    const other = Number(values[1 - index][0].value);
    const diff = n > other ? '<small class="higher">+' + (n - other) + '</small>' : '';
    const ratio = n / Math.max(1, n, other);
    return '<div class="stat-value"><b>' + n + '</b>' + diff + '</div>'
      + '<svg class="stat-bar" viewBox="0 0 100 3" preserveAspectRatio="none" aria-hidden="true">'
      + '<rect width="' + (ratio * 100).toFixed(2) + '" height="3" rx="1"/></svg>';
  }
  return items.map(e => '<div class="compare-text">' + (e.status === 'conflict'
    ? '<span class="weak">存在分歧</span> ' : '') + esc(e.value)
    + (e.version ? ' <small class="muted">' + esc(e.version) + '</small>' : '') + '</div>').join('');
}

function compareSources(records, names) {
  const sources = new Map();
  records.forEach((record, side) => {
    Object.entries(record).forEach(([key, entries]) => entries.forEach(item => {
      const id = [side, item.url, item.basis, item.version, item.date, item.method].join('|');
      if (!sources.has(id)) sources.set(id, {item, name: names[side], fields: new Set(), links: new Set()});
      sources.get(id).fields.add(key);
      (item.links || []).forEach(url => sources.get(id).links.add(url));
    }));
  });
  return '<details class="references"><summary>' + icon('i-book') + '核对字段来源 · ' + sources.size + ' 组</summary>'
    + Array.from(sources.values()).map(({item, name, fields, links}) => '<article class="evidence">'
      + '<b>' + esc(name + ' · ' + Array.from(fields).join('、')) + '</b>'
      + '<p class="muted small">' + esc([item.basis, item.version || '未标版本', item.date,
        item.method === 'html_fields' ? '网页字段' : ''].filter(Boolean).join(' · ')) + '</p>'
      + (item.url ? sourceAnchor(item.url) : '<span class="muted">无外部链接</span>') + ' '
      + Array.from(links).filter(url => url !== item.url).map(u => sourceAnchor(u)).join(' ') + '</article>').join('')
    + '</details>';
}

function renderCompare() {
  const group = comparisonGroup;
  const catalog = PLAYER[group];
  const names = Object.keys(catalog).sort((a, b) => a.localeCompare(b, 'zh-CN'));
  const picks = selections[group];
  document.querySelectorAll('#compare-mode button').forEach(b => b.setAttribute('aria-pressed', b.dataset.group === group));
  if (names.length < 2) {
    $('compare-sheet').innerHTML = emptyState('i-columns', '可对比的资料不足', '请先在资料维护中核对内置资料。');
    return;
  }
  if (!names.includes(picks[0])) picks[0] = names[0];
  if (!names.includes(picks[1]) || picks[1] === picks[0]) picks[1] = names.find(n => n !== picks[0]);
  const records = picks.map(name => catalog[name]);
  const order = compareOrder[group];
  const keys = [...new Set([...order, ...Object.keys(records[0]), ...Object.keys(records[1])])];
  const fields = keys.filter(f => records.some(r => r[f]));
  const role = group === 'roles';
  const unversioned = records.some(record => Object.values(record).some(v => v.some(item => !item.version)));
  const rows = fields.map(field => {
    const values = records.map(r => r[field] || []);
    return '<tr><th scope="row">' + esc(field) + '</th>' + values.map((_, i) =>
      '<td class="side-' + i + '">' + fieldDisplay(values, i, field) + '</td>').join('') + '</tr>';
  });
  $('compare-sheet').innerHTML = '<div class="desk-heading"><h3>' + (role ? '初始属性对比' : '弧盘资料对比')
    + '</h3><span class="weak small">' + icon('i-info')
    + esc(unversioned ? '有未标版本的资料' : '请核对版本和适用范围') + '</span></div>'
    + '<table class="vs-table"><thead><tr><th scope="col"><button class="swap ghost" data-swap aria-label="交换左右">'
    + icon('i-swap') + '<span>交换</span></button></th>'
    + picks.map((n, i) => '<th scope="col">' + compareSelector(names, n, i) + '</th>').join('')
    + '</tr></thead><tbody>' + rows.join('') + '</tbody></table>'
    + '<p class="muted small">' + (role ? '差值只比较同口径的初始面板。未标版本时限同站同类字段，不表示角色强度。'
      : '同一阶数的效果并排列出。过往获取方式不代表当前仍开放。') + '</p>'
    + compareSources(records, picks);
}

function matchesEvent(e, query) {
  return !query || [e.title, e.text, e.version, ...e.subjects].some(value =>
    String(value || '').toLowerCase().includes(query.toLowerCase()));
}

/* 按截止时间定位，与左栏的公告发布顺序区分。只采用资料中明确标出的排期。 */
function closingSoon(events) {
  return events.map((event, index) => ({event, index})).filter(({event}) =>
    event.end && ['公告时段内', '未到开始日'].includes(event.state))
    .sort((a, b) => a.event.end.localeCompare(b.event.end) || a.index - b.index).slice(0, 5);
}

function renderDeadlines(events) {
  const box = $('deadlines');
  const rows = closingSoon(events);
  box.hidden = !rows.length;
  if (!box.dataset.ready) {
    box.open = !window.matchMedia || window.matchMedia('(min-width:761px)').matches;
    box.dataset.ready = '1';
  }
  const years = [...new Set(rows.map(({event}) => event.end.slice(0, 4)))];
  $('deadline-count').textContent = rows.length ? years.join(' / ') + ' 年 · ' + rows.length + ' 项' : '';
  $('deadline-list').innerHTML = rows.map(({event, index}) => {
    const end = event.end;
    return '<button type="button" data-deadline="' + index + '" aria-controls="event-' + index
      + '" aria-label="' + esc(event.title + '，' + end + ' 截止，查看来源') + '">'
      + '<time datetime="' + esc(end.replace(' ', 'T')) + '+08:00" title="' + esc(end) + '">'
      + '<b>' + esc(monthDay(end)) + '</b><small>' + esc(end.slice(11)) + '</small></time>'
      + '<span>' + esc(event.title) + '</span><i aria-hidden="true"></i></button>';
  }).join('');
}

function renderTimeline() {
  const scope = $('time-scope').value;
  const kind = $('time-kind').value;
  const search = $('time-search').value.trim();
  const watched = PLAYER.watch;
  const events = knownEvents().filter(e => (!kind || kind === e.kind) && matchesEvent(e, search)
    && (!scope || scope === e.state || (scope === '已收藏' && watched.some(w => matchesEvent(e, w.name)))));
  let last = '';
  renderDeadlines(events);
  const entries = events.map((e, index) => {
    const date = e.published;
    const divider = last !== date ? '<h3 class="day-title">' + esc(date.replace(/-/g, '.')) + ' <small>发布</small></h3>' : '';
    last = date;
    const state = e.state;
    const color = state === '公告时段内' ? 'active-period' : ['延迟通知', '已修订'].includes(state) ? 'revision' : '';
    const range = [e.start, e.condition, e.end ? '至 ' + e.end : ''].filter(Boolean).join(' ');
    const revised = e.related ? '<p class="related">' + (state === '已修订' ? '后续修订' : '关联公告')
      + '　' + sourceAnchor(e.related.url, e.related.published + ' · ' + e.related.title) + '</p>' : '';
    const term = e.subjects[0] || e.title;
    return divider + '<article id="event-' + index + '" data-kind="' + esc(e.kind) + '" class="entry sheet ' + color + '"><div class="entry-top"><span class="eyeline">'
      + esc([e.version, e.kind].filter(Boolean).join(' · ')) + '</span><span class="period">' + esc(state) + '</span>'
      + watchButton(term, false) + '</div><h3>' + esc(e.title) + '</h3>'
      + (range ? '<p class="period-range">' + icon('i-clock') + esc(range) + '</p>' : '')
      + revised + '<details class="references"><summary>查看内容与出处' + (e.ai ? (e.reviewed ? ' · AI 摘要已核对' : ' · AI 摘要待复核') : e.derived ? ' · 官网原文自动整理' : '')
      + '</summary><p>' + esc(e.text) + '</p><p>' + articleLinks(e) + '</p></details></article>';
  });
  $('events').innerHTML = entries.join('') || emptyState('i-calendar', '没有匹配的排期', '可清除筛选或更换关键词。')
    + '<button data-stream="">显示所有公告</button>';
  $('watch-count').textContent = watched.length + ' / 50';
  $('watch-list').innerHTML = watched.map(w => {
    const group = ['roles', 'arcs'].find(k => Object.prototype.hasOwnProperty.call(PLAYER[k], w.name));
    const actions = w.event ? '<button class="ghost" data-stream="' + esc(w.name) + '">时间线</button>' : '';
    return '<article class="interest"><div class="desk-heading"><strong>' + esc(w.name) + '</strong>'
      + (w.changed ? '<span class="period active-period">有更新</span>' : '') + watchButton(w.name, false) + '</div>'
      + '<p class="muted small">' + esc(w.hint) + '</p><div class="row">' + actions
      + (group ? '<button class="ghost" data-compare="' + esc(w.name) + '" data-type="' + group + '">查看属性</button>' : '')
      + (w.changed ? '<button data-seen="' + esc(w.name) + '">标为已读</button>' : '') + '</div></article>';
  }).join('') || '<div class="watch-empty"><svg class="watch-orbit" aria-hidden="true" viewBox="0 0 200 68" fill="none" stroke="currentColor" stroke-linejoin="round"><circle cx="100" cy="34" r="32" opacity=".2" stroke-dasharray="3 5"/><circle cx="100" cy="34" r="26" opacity=".1" fill="currentColor"/><ellipse cx="100" cy="34" rx="75" ry="12" transform="rotate(-11 100 34)" opacity=".47"/><path d="M88 20q0-3 3-3h18q3 0 3 3v31l-12-9-12 9Z" stroke-width="2" fill="var(--bg-card)"/><path d="M100 22q0 6 6 7-6 1-6 7-1-6-6-7 5-1 6-7ZM149 13q0 5 4 5-4 1-4 5-1-4-4-5 4 0 4-5Z" fill="currentColor"/><circle cx="55" cy="52" r="2" fill="currentColor"/><path d="M8 37h13m-9-6h16m144 1h20m-14 6h9" opacity=".48"/></svg><p>收藏感兴趣的角色或活动</p></div>';
}

function paintPlayer(data) {
  if (data.home?.[0] !== PLAYER?.home?.[0]) focusKey = '';
  PLAYER = data;
  $('watch-pin').hidden = !data.unread;
  $('tab-timeline').setAttribute('aria-label', data.unread ? '时间线，有 ' + data.unread + ' 项更新' : '时间线');
  renderLaunch();
  if ($('panel-compare').classList.contains('active')) renderCompare();
  if ($('panel-timeline').classList.contains('active')) renderTimeline();
}

async function loadPlayer() {
  const ticket = ++playerSequence;
  try {
    const data = await api('/api/player');
    if (ticket === playerSequence) paintPlayer(data);
  } catch (error) {
    if (ticket !== playerSequence) return;
    $('edition-note').hidden = true;
    const html = emptyState('i-warn', '无法读取资料', describeError(error)) + '<button data-reload-player>重试</button>';
    ['today', 'events', 'compare-sheet'].forEach(id => { $(id).innerHTML = html; });
  }
}

let savingInterest = false;
async function changeInterest(name, action) {
  if (!PLAYER || savingInterest || !name) return;
  const record = PLAYER.watch.find(w => w.name === name);
  action = action || (record ? 'remove' : 'add');
  try {
    savingInterest = true;
    ++playerSequence;
    const data = await api('/api/player/watch', {method: 'POST', body: {
      name, action, fingerprint: action === 'seen' && record ? record.fingerprint : '',
    }});
    ++playerSequence;
    paintPlayer(data);
    toast(({add: '已收藏', remove: '已取消收藏', seen: '已标为已读'})[action] + ' · ' + name, 'ok');
    if (action === 'add') $('watch-input').value = '';
  } catch (error) {
    toast(describeError(error), 'error');
    await loadPlayer();
  } finally { savingInterest = false; }
}

function bindPlayer() {
  $('next-asks').addEventListener('click', renderStarterAsks);
  if ($('launch-toggle')) {
    $('launch-toggle').addEventListener('click', () => {
      const launch = $('launch');
      const expand = launch.hidden;
      launch.hidden = !expand;
      $('launch-toggle').textContent = expand ? '收起看板' : '展开首页看板';
      $('launch-toggle').setAttribute('aria-expanded', String(expand));
      const log = $('chat-log');
      if (expand) log.scrollTop = 0;
      else log.scrollTop = log.scrollHeight;
    });
  }
  if ($('launch-cover-btn')) {
    $('launch-cover-btn').addEventListener('click', () => $('choose-scene')?.click());
  }
  $('new-chat').addEventListener('click', () => {
    if (CHAT_ABORT) { toast('请先停止或等待本次回答完成'); return; }
    if (typeof resetChatSession === 'function') {
      resetChatSession();
      return;
    }
    CHAT_HISTORY = [];
    $('chat-log').querySelectorAll('.bubble').forEach(el => el.remove());
    $('launch').hidden = false;
    if ($('launch-bar')) $('launch-bar').hidden = true;
    if ($('launch-toggle')) {
      $('launch-toggle').textContent = '展开首页看板';
      $('launch-toggle').setAttribute('aria-expanded', 'false');
    }
    $('new-chat').hidden = true;
    $('chat-log').scrollTop = 0;
    $('question').value = '';
    autoGrowQuestion();
    renderStarterAsks();
    loadPlayer();
    $('question').focus();
  });
  $('compare-mode').addEventListener('click', e => {
    const button = e.target.closest('button[data-group]');
    if (button && PLAYER) { comparisonGroup = button.dataset.group; renderCompare(); }
  });
  $('compare-sheet').addEventListener('change', e => {
    const select = e.target.closest('select[data-side]');
    if (!select) return;
    const picks = selections[comparisonGroup];
    const index = Number(select.dataset.side);
    if (picks[1 - index] === select.value) picks.reverse();
    else picks[index] = select.value;
    renderCompare();
    $('compare-sheet').querySelectorAll('select')[index].focus({preventScroll: true});
  });
  $('watch-form').addEventListener('submit', e => {
    e.preventDefault();
    changeInterest($('watch-input').value.trim(), 'add');
  });
  ['time-kind', 'time-search', 'time-scope'].forEach(id => $(id).addEventListener('input', () => {
    if (PLAYER) renderTimeline();
  }));
  $('app').addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    const d = b.dataset;
    if (d.swap !== undefined) {
      selections[comparisonGroup].reverse();
      renderCompare();
      $('compare-sheet').querySelector('[data-swap]').focus({preventScroll: true});
    } else if (d.focus) {
      focusKey = d.focus;
      const index = Array.from(document.querySelectorAll('[data-focus]')).indexOf(b);
      renderLaunch();
      const active = document.querySelectorAll('[data-focus]')[index];
      if (active) active.focus({preventScroll: true});
    } else if (d.deadline !== undefined) {
      const article = $('event-' + d.deadline);
      if (!article) return;
      article.querySelector('details').open = true;
      article.querySelector('summary').focus({preventScroll: true});
      article.scrollIntoView({block: 'center'});
    } else if (d.save) changeInterest(d.save);
    else if (d.seen) changeInterest(d.seen, 'seen');
    else if (d.stream !== undefined) {
      $('time-search').value = d.stream;
      $('time-scope').value = $('time-kind').value = '';
      switchTab('timeline', true);
      $('panel-timeline').scrollTop = 0;
    } else if (d.compare) {
      comparisonGroup = d.type;
      selections[comparisonGroup][0] = d.compare;
      switchTab('compare', true);
    } else if (d.reloadPlayer !== undefined) loadPlayer();
  });
}
