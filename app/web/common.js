/* 异环 RAG 知识助手 —— 前端逻辑（原生 JS，无构建链） */
'use strict';

const $ = (id) => document.getElementById(id);
let APP_STATE = null;
let CURRENT_CONFIG = null;
let CHAT_HISTORY = [];
let CHAT_ABORT = null;
let CHAT_WEB_DEFAULT = false;
let TOAST_TIMER = null;         // 同一时刻只允许一个 toast 倒计时，否则先来的那次会提前藏掉后来的提示
let polling = null;
let updateWasRunning = false;   // 用于捕捉「自动更新刚跑完」，好刷新推荐问题
let updatePollErrors = 0;       // 连续失败次数：只在第 3 次开始提示，避免刷屏
let updateErrorShown = false;
let seedRetrying = false;

/* ------------------------------------------------------------------ */
/* 基础工具                                                            */
/* ------------------------------------------------------------------ */

function toast(message, kind) {
  const box = $('toast');
  box.textContent = message;
  box.className = 'toast ' + (kind || '');
  if (TOAST_TIMER) clearTimeout(TOAST_TIMER);
  TOAST_TIMER = setTimeout(() => { box.classList.add('hidden'); TOAST_TIMER = null; }, 3600);
}

async function api(path, options) {
  const opts = Object.assign({ headers: {} }, options || {});
  // 上传壁纸时 body 是 File/Blob：原样发送，不要 JSON 序列化（也不用 multipart，避免额外依赖）
  const isRaw = typeof Blob !== 'undefined' && opts.body instanceof Blob;
  if (opts.body && typeof opts.body !== 'string' && !isRaw) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(opts.body);
  }
  const response = await fetch(path, opts);
  const text = await response.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (e) { data = { detail: text }; }
  if (!response.ok) {
    const detail = (data && (data.detail || data.message)) || response.statusText;
    // 把 HTTP 状态码挂在错误对象上：humanizeError 靠它分流，
    // 免得只靠报文文本正则——服务端返回的 detail 是中文长句时，
    // 「403 令牌失效」可能被误判成别的类别。
    const error = new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    error.status = response.status;
    throw error;
  }
  return data;
}

function esc(value) {
  return String(value === undefined || value === null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

/**
 * 只放行 http/https 绝对地址。esc() 挡的是 HTML 注入，挡不住协议本身：
 * `href="javascript:…"` 里既没有引号也没有尖括号，转义对它毫无作用，
 * 以前只有 CSP 在兜底。来源 URL 全部来自抓取的第三方页面，所以这里
 * 从源头判协议，别的协议（javascript:/data:/vbscript: 等）一律返回空串。
 */
function safeHref(value) {
  const url = String(value === undefined || value === null ? '' : value).trim();
  return /^https?:\/\//i.test(url) ? url : '';
}

/**
 * 渲染一个站外链接。innerHtml 由调用方自行 esc()。地址不合法时降级成
 * 不可点的纯文本，而不是留下一个 href="" 会把页面滚回顶部的空锚点。
 */
function linkOrText(url, innerHtml, title) {
  const href = safeHref(url);
  if (!href) return '<span class="muted">' + innerHtml + '</span>';
  return '<a href="' + esc(href) + '" target="_blank" rel="noopener"'
    + (title ? ' title="' + esc(title) + '"' : '') + '>' + innerHtml + '</a>';
}

/**
 * 读一个数字输入框。原来到处写 `parseFloat(x) || 默认值`，填 0 会被当成
 * 「没填」而静默换成默认值；这里只有真的不是数字时才回退（0 是合法值）。
 */
function numberValue(id, fallback) {
  const raw = $(id) && $(id).value;
  const value = parseFloat(raw);
  return Number.isFinite(value) ? value : fallback;
}

/**
 * 把错误压成一行可直接放进 toast / 状态栏的话。
 * 以前非聊天的调用点都是直接拼 `error.message`，用户看到的是服务端的原始报文
 * （中文长句、甚至整个 JSON）；这里复用 humanizeError 的分类结论，只取标题与建议。
 */
function stripHtmlTags(html) {
  let out = '', inTag = false;
  for (let i = 0; i < html.length; i++) {
    const ch = html[i];
    if (ch === '<') inTag = true;
    else if (ch === '>') inTag = false;
    else if (!inTag) out += ch;
  }
  return out.trim();
}

function describeError(error) {
  const raw = String((error && error.message) || error || '未知错误');
  const box = humanizeError(error);
  const title = (box.match(/<div class="err-title">([\s\S]*?)<\/div>/) || [])[1] || '';
  const hint = (box.match(/<div class="err-hint">([\s\S]*?)<\/div>/) || [])[1] || '';
  const plainTitle = stripHtmlTags(title);
  const plainHint = stripHtmlTags(hint);
  if (plainTitle && plainTitle !== '请求失败') {
    return plainHint ? plainTitle + '——' + plainHint : plainTitle;
  }
  return raw.length > 160 ? raw.slice(0, 160) + '…' : raw;
}

/**
 * 列表请求防竞态：同一个 key 只认最后一次发出的响应。
 * 原来每个 loader 各写一遍 `const rows = await api(...)` 再直接渲染，
 * 快速连打搜索框时先发的慢响应会盖住后发的快响应，界面显示与输入不匹配。
 */
let nextLoadSequence = 0;
const LOAD_SEQ = new Map();

/**
 * 同一个 key 只认最后一次发出的请求；可选地把结果交给 paint 去渲染。
 * options.priority === 'low' 用于后台轮询：当有别的请求（用户操作）正在
 * 同一个 key 上飞行时，这次轮询整个跳过——不渲染、也不计序号，
 * 因此不会把用户操作的结果覆盖掉。
 *
 * run 会收到一个 isStale() 谓词：序号检查发生在 run() 返回之后，所以
 * 「在 run 内部直接写 DOM」的加载器（loadFacts/loadDocuments/loadTopics/
 * loadSources）必须在每次写 DOM 前自己问一句 isStale()，否则一个慢响应
 * 仍会盖掉后发的新响应。只用 opts.paint 渲染的加载器天然安全。
 */
function latestOnly(key, run, onError, options) {
  const opts = options || {};
  if (opts.priority === 'low' && LOAD_SEQ.get(key)) {
    return Promise.resolve(undefined);
  }
  const seq = ++nextLoadSequence;
  LOAD_SEQ.set(key, seq);
  const isStale = () => LOAD_SEQ.get(key) !== seq;
  return Promise.resolve()
    .then(() => run(isStale))
    .then((value) => {
      if (isStale()) return undefined;   // 已有更新的请求，丢弃这次结果
      if (value !== undefined && opts.paint) opts.paint(value);
      return value;
    })
    .catch((error) => {
      if (isStale()) return undefined;
      // onError 既可能是位置参数，也可能是 options.onError：以前只读前者，
      // 于是调用方写在 options 里的错误处理（如轮询失败要连续 3 次才提示）
      // 全成了死代码，默认 toast 每轮都弹。
      const handler = onError || opts.onError;
      if (handler) handler(error);
      else toast(describeError(error), 'error');
      return undefined;
    })
    .finally(() => {
      if (LOAD_SEQ.get(key) === seq) LOAD_SEQ.delete(key);
    });
}

/** 内联 SVG 图标（sprite 定义在 index.html，图标全部由代码绘制，不含任何图片素材） */
function icon(name, cls) {
  return '<svg class="i' + (cls ? ' ' + cls : '') + '" aria-hidden="true"><use href="#' + name + '" /></svg>';
}

/** 带图标的按钮文案：直接改 textContent 会把图标冲掉，所以统一走这里 */
function setButton(button, label, iconName, disabled) {
  if (!button) return;
  button.innerHTML = (iconName ? icon(iconName) : '') + esc(label);
  button.disabled = !!disabled;
}

/** 空态：告诉用户「为什么空」以及「下一步做什么」 */
function emptyState(iconName, title, hint) {
  return '<div class="empty">' + icon(iconName, 'lg')
    + '<div class="empty-title">' + esc(title) + '</div>'
    + (hint ? '<div class="empty-hint">' + esc(hint) + '</div>' : '')
    + '</div>';
}

/** 把技术味很重的报错翻译成「发生了什么 + 该怎么办」 */
function humanizeError(error) {
  const raw = String((error && error.message) || error || '未知错误');
  const status = Number((error && error.status) || 0);
  let title = '请求失败';
  let hint = '可以重试一次；若一直失败，请到「设置」页确认模型配置是否正确。';
  const KEY_LIKE = /密钥|api[\s_-]?key|模型服务|invalid|未授权/i;
  const TOO_LONG_LIKE = /string_too_long|too_long|at most 4000/i;
  if ((status === 422 || /422/.test(raw)) || TOO_LONG_LIKE.test(raw)) {
    // 服务端对问题长度有 4000 字上限，超长会返回 422。
    // 这个分支必须排在「密钥/无效」之前：422 的报文里常带 api/无效/未授权 这类词，
    // 否则会被误报成「模型服务拒绝、密钥无效」，把人引到完全错误的地方。
    title = '请求内容不合法或问题太长';
    hint = '单个问题上限 4000 字，请精简后重试（可以把长材料分次提问）。';
  } else if ((status === 401 || status === 403) && !KEY_LIKE.test(raw)) {
    // 本地服务的 401/403 基本只有一个来源：会话令牌失效（刷新页面即可拿到新令牌）。
    // 但模型服务商把 401/403 透传上来时报文里会带「密钥」之类的字样，那种情况走下面的分支。
    title = '本地服务拒绝了这次请求（会话令牌已失效）';
    hint = '刷新页面即可拿到新令牌；若刷新后仍失败，请重新打开程序。';
  } else if (/更换模型服务地址后需要重新填写 API Key/.test(raw)) {
    // 这句是程序自己发的（保存或探针发现「换了地址却还在用旧密钥」时的拒绝理由）。
    // 必须排在下面那条「密钥/无效」正则之前，否则它会被归成「密钥无效或无权限」，
    // 用户以为 Key 打错了，而实际要做的是重新粘贴一次。
    title = '换了模型服务地址，需要重新粘贴一次 API Key';
    hint = '为避免把已保存的密钥发送到新地址，程序不会自动带过去；粘贴后保存即可（同一台主机只改路径不用重填）。';
  } else if (/401|403|未授权|密钥|api[\s_-]?key|invalid/i.test(raw)) {
    title = '模型服务拒绝了这次请求（密钥无效或无权限）';
    hint = '到「设置」页重新粘贴 API Key，保存后点「测试连接」；也可能是余额或额度用完了。';
  } else if (/404|model.*not|模型不存在|no such model/i.test(raw)) {
    title = '模型名可能不对';
    hint = '到「设置」页点「拉取可用模型」，从服务商返回的真实列表里选一个。';
  } else if (/timeout|超时|timed out/i.test(raw)) {
    title = '请求超时';
    hint = '网络不稳定或所选模型响应较慢；可在「设置 → 高级设置」里调大超时时间再试。';
  } else if (/429|rate|限流|too many|quota/i.test(raw)) {
    title = '触发了服务商限流（429）';
    hint = '等待几十秒再试；免费额度的模型更容易被限流。';
  } else if (/Failed to fetch|NetworkError|enotfound|连接|network/i.test(raw)) {
    title = '连不上服务';
    hint = '检查网络或代理设置；如果本地服务已经退出，重新打开程序即可。';
  } else if (/尚未配置|未配置模型|没有配置/i.test(raw)) {
    title = '还没有配置模型';
    hint = '到「设置」页选服务商并粘贴 API Key 就能获得 AI 总结；不配置也可以检索本地知识库。';
  }
  return '<div class="err-box">'
    + '<div class="err-title">' + icon('i-warn') + esc(title) + '</div>'
    + '<div class="err-hint">' + esc(hint) + '</div>'
    + '<details><summary class="muted small">查看原始错误</summary><pre class="err-raw">' + esc(raw) + '</pre></details>'
    + '</div>';
}

/* 极简 Markdown 渲染：先转义再套用有限语法，避免 XSS；保护代码块、支持表格与有序列表 */
function renderMarkdown(text, citations = null) {
  let html = esc(text || '');
  const saved = [];
  const stash = (fragment) => {
    const token = '\u0002B' + saved.length + '\u0003';
    saved.push(fragment);
    return token;
  };
  // 1) 先抽离围栏代码块与行内代码，防止内部的 # / ** / [1] 被二次替换破坏
  html = html.replace(/```[^\n]*\n?([\s\S]*?)```/g, (m, code) =>
    stash('<pre class="log small">' + code.replace(/^\n+|\n+$/g, '') + '</pre>'));
  html = html.replace(/`([^`\n]+)`/g, (m, code) => stash('<code>' + code + '</code>'));
  // 2) 行内格式与可点击引用角标
  html = html.replace(/^### (.*)$/gm, '<h3>$1</h3>');
  html = html.replace(/^## (.*)$/gm, '<h2>$1</h2>');
  html = html.replace(/^# (.*)$/gm, '<h1>$1</h1>');
  html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  const indices = citations && new Set(citations.map(item => item.index));
  html = html.replace(/\[([1-9]\d{0,2})\]/g, (match, index) => {
    if (indices && !indices.has(Number(index))) return match;
    return '<button type="button" class="cite-chip" data-cite-idx="' + index
      + '" title="查看第 ' + index + ' 条来源">' + match + '</button>';
  });
  // 引用块在转义和保护代码之后识别。前后补空行，避免相邻段落吞掉块级标签。
  html = html.replace(/(?:^ {0,3}&gt;[^\n]*(?:\n|$))+/gm, block =>
    '\n\n<blockquote>' + block.trimEnd().replace(/^ {0,3}&gt;[ \t]?/gm, '').replace(/\n/g, '<br />')
      + '</blockquote>\n\n');
  // 3) Markdown 表格（表头 + 分隔行 + 数据行）
  const splitRow = (line) => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
  html = html.replace(
    /(?:^|\n)([^\n]*\|[^\n]*)\n([ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(?:\|[ \t]*:?-{2,}:?[ \t]*)+\|?[ \t]*)\n((?:[^\n]*\|[^\n]*(?:\n|$))+)/g,
    (match, headLine, sepLine, bodyBlock) => {
      const lead = match.startsWith('\n') ? '\n' : '';
      const headers = splitRow(headLine);
      const bodyLines = bodyBlock.trimEnd().split('\n').filter((l) => l.includes('|'));
      if (!headers.length || !bodyLines.length) return match;
      const thead = '<thead><tr>' + headers.map((c) => '<th>' + c + '</th>').join('') + '</tr></thead>';
      const tbody = '<tbody>' + bodyLines.map((row) =>
        '<tr>' + splitRow(row).map((c) => '<td>' + c + '</td>').join('') + '</tr>').join('') + '</tbody>';
      return lead + stash('<div class="md-table-wrap"><table class="md-table">' + thead + tbody + '</table></div>') + '\n';
    }
  );
  // 4) 无序列表与有序列表：连续行合并成一个 <ul> / <ol>，避免非法嵌套进 <p>
  html = html.replace(/(?:^[ \t]*[-*] .*(?:\n|$))+/gm, (block) => {
    const items = block.split('\n')
      .filter((line) => /^[ \t]*[-*] /.test(line))
      .map((line) => '<li>' + line.replace(/^[ \t]*[-*] /, '') + '</li>')
      .join('');
    return stash('<ul>' + items + '</ul>') + '\n';
  });
  html = html.replace(/(?:^[ \t]*\d+\. .*(?:\n|$))+/gm, (block) => {
    const items = block.split('\n')
      .filter((line) => /^[ \t]*\d+\. /.test(line))
      .map((line) => '<li>' + line.replace(/^[ \t]*\d+\. /, '') + '</li>')
      .join('');
    return stash('<ol>' + items + '</ol>') + '\n';
  });
  // 5) 分段并还原占位块
  html = html.split(/\n{2,}/).map((block) => {
    const trimmed = block.trim();
    if (!trimmed) return '';
    if (/^<(h\d|ul|ol|pre|li|div|table|blockquote)/.test(trimmed) || /^\u0002B\d+\u0003$/.test(trimmed)) return trimmed;
    return '<p>' + trimmed.replace(/\n/g, '<br />') + '</p>';
  }).filter(Boolean).join('');
  html = html.replace(/\u0002B(\d+)\u0003/g, (m, i) => saved[Number(i)]);
  return html;
}

function sourceTag(type) {
  const labels = {
    official: '官方', wiki: 'WIKI', community: '社区', seed: '内置', manual: '手动',
    narrative: '叙事', news: '公告'
  };
  const cls = type === 'official' ? 'official' : (type === 'wiki' ? 'wiki' : '');
  return '<span class="tag ' + cls + '">' + esc(labels[type] || type || '未知') + '</span>';
}

// 来源级徽标：施工中、反爬限读、第二结构化图鉴与叙事/世界观来源都要在列表里一眼看见
function sourceBadges(source) {
  const note = String((source && source.note) || '');
  const cls = String((source && source.source_class) || '');
  const kind = String((source && source.kind) || '');
  const id = String((source && source.id) || '');
  let html = '';
  if (source && source.paused_reason) {
    html += '<span class="tag warn">暂停使用</span>';
  } else if (note.indexOf('施工中') >= 0) {
    html += '<span class="tag warn" title="' + esc(note) + '">施工中·可靠性待确认</span>';
  }
  if (kind === 'ntestation' || kind === 'ntestation_arc' || note.indexOf('第二结构化图鉴') >= 0) {
    html += '<span class="tag wiki" title="' + esc(note || '遵循 robots.txt 10 秒抓取间隔') + '">第二图鉴源 · 10s 限速</span>';
  }
  if (id === '3dm_guides' || note.indexOf('反爬') >= 0) {
    html += '<span class="tag warn" title="' + esc(note || '站点启用前端反爬校验，仅保留历史攻略') + '">反爬限读 · 仅历史</span>';
  }
  if (cls === 'narrative' || note.indexOf('叙事/世界观') >= 0) {
    html += '<span class="tag narrative">叙事/世界观·不参与字段投票</span>';
  }
  if (source && source.no_vote) {
    html += '<span class="tag warn">不参与字段投票</span>';
  }
  return html;
}

function siteLabel(url) {
  const raw = String(url || '');
  if (!raw) return '';
  let host = '';
  try {
    host = new URL(raw).hostname.replace(/^www\./, '').toLowerCase();
  } catch (error) {
    return '';
  }
  if (host === 'ntestation.com' || host.endsWith('.ntestation.com')) return '异环信息站';
  if (host === 'wywyx.com' || host.endsWith('.wywyx.com')) return '玩一玩';
  if (host === 'yh.wanmei.com' || host.endsWith('.yh.wanmei.com')) return '国服官网';
  if (host === 'moegirl.org.cn' || host.endsWith('.moegirl.org.cn')) return '萌娘百科';
  if (host === 'gamersky.com' || host.endsWith('.gamersky.com')) return '游民星空';
  if (host === '3dmgame.com' || host.endsWith('.3dmgame.com')) return '3DM';
  if (host === 'gamewith.net' || host === 'gamewith.ai' || host.endsWith('.gamewith.net') || host.endsWith('.gamewith.ai')) return 'GameWith';
  return '';
}

function fmtTime(value) {
  if (!value) return '';
  return String(value).replace('T', ' ').slice(0, 16);
}
