'use strict';

/* ------------------------------------------------------------------ */
/* 服务商预设与模型列表                                                */
/* ------------------------------------------------------------------ */

let PROVIDERS = [];
let PROVIDER_MAP = {};

async function loadProviders() {
  if (PROVIDERS.length) return;
  try {
    const data = await api('/api/providers');
    PROVIDERS = data.providers || [];
    PROVIDER_MAP = {};
    PROVIDERS.forEach((item) => { PROVIDER_MAP[item.id] = item; });
    const optionsHtml = PROVIDERS.map((item) =>
      '<option value="' + esc(item.id) + '">' + esc(item.label) + '</option>').join('');
    $('llm-preset').innerHTML = optionsHtml;
    if ($('wizard-provider')) $('wizard-provider').innerHTML = optionsHtml;
  } catch (error) {
    toast('读取服务商列表失败：' + describeError(error), 'error');
  }
}

function localWithoutKey(preset, address) {
  if (!preset?.local_default || (address.trim().replace(/\/+$/, '') || preset.base_url) !== preset.base_url) return false;
  const saved = CURRENT_CONFIG?.llm;
  // 同一本机服务明确保存过的 Key 仍可沿用。云端及其他地址的 Key 不能带过来。
  return !(saved?.key?.set && saved.preset === preset.id
    && ((saved.base_url || '').trim().replace(/\/+$/, '') || preset.base_url) === preset.base_url);
}

function currentPreset() {
  return PROVIDER_MAP[$('llm-preset').value] || null;
}

// 协议显示名：设置页与向导都要用，合并成一份常量（原来是两处各写一遍，容易改漏）
const PROTOCOL_LABELS = {
  openai: 'OpenAI 兼容协议', anthropic: 'Anthropic 原生协议', gemini: 'Google Gemini 原生协议'
};

/** 切换服务商时：自动填好 Base URL；**不预填模型名**（避免过时的默认值造成误判） */
function applyPreset(keepExisting) {
  const preset = currentPreset();
  if (!preset) return;
  $('llm-protocol-label').textContent = PROTOCOL_LABELS[preset.protocol] || preset.protocol;
  const note = $('llm-preset-note');
  note.innerHTML = esc(preset.note || '')
    + (preset.docs ? '　' + linkOrText(preset.docs, '服务商说明 →') : '');
  if (keepExisting) return;
  $('llm-base').value = preset.base_url || '';
  // 模型名留空：各家模型迭代很快，预填一个过时的名字会显得配置仍然有效
  $('llm-model').value = '';
  resetModelOptions('llm');
  $('llm-model-note').textContent = '换服务商后请重新点「拉取可用模型」——不同服务商的模型名不通用。';
  clearDraftKey(localWithoutKey(preset, $('llm-base').value)
    ? localKeyHint() : '换了服务商，请填写所选服务的 Key。');
}

function localKeyHint() {
  return CURRENT_CONFIG?.llm?.key?.set
    ? '默认本机地址可免密。留空并保存后，将清除原服务的密钥。'
    : '默认本机地址可留空 Key。拉取列表后选择已安装的本地模型。';
}

async function clearSavedKey() {
  const button = $('llm-clear-key');
  if (button.disabled || !confirm('清除本机已保存的模型密钥？不会保存其他未提交的修改。')) return;
  button.disabled = true;
  try {
    if (await saveConfig({ llm: { api_key: '' } }, '已清除模型密钥')) {
      resetModelOptions('llm');
      $('llm-key-state').textContent = '已清除原密钥。输入框中的新密钥需另行保存。';
    }
  } finally {
    button.disabled = !CURRENT_CONFIG?.llm?.key?.set;
  }
}

function clearDraftKey(message) {
  $('llm-key').value = '';
  $('llm-key-state').textContent = message;
}

/* --- 自定义模型下拉（替代 datalist，行为可控；设置页与首启向导共用同一套实现） --- */

let MODEL_OPTIONS = [];
let WIZARD_MODEL_OPTIONS = [];
let COMBO_MAIN = null;
let COMBO_WIZARD = null;
// 地址、账号或服务商变更后，同一表单旧请求的成功、失败和 finally 都不能改动新状态。
const modelRequests = { llm: 0, wizard: 0 };
let wizardTestId = 0;

function resetWizardTest() {
  wizardTestId++;
  $('wizard-result').textContent = '';
}

function resetModelOptions(form) {
  modelRequests[form]++;
  if (form === 'wizard') {
    WIZARD_MODEL_OPTIONS = [];
    if (COMBO_WIZARD) COMBO_WIZARD.hide();
    resetWizardTest();
  } else {
    MODEL_OPTIONS = [];
    hideModelList();
  }
  $(form + '-model-list').replaceChildren();
  $(form + '-model-note').textContent = '';
  setButton($(form === 'wizard' ? 'wizard-fetch' : 'llm-models'), '拉取可用模型', 'i-refresh', false);
}

function buildCombo(opts) {
  const input = $(opts.input);
  const list = $(opts.list);
  const toggle = $(opts.toggle);
  const combo = {
    hide() { list.classList.add('hidden'); },
    render(filter) {
      const options = opts.options() || [];
      const keyword = (filter || '').trim().toLowerCase();
      const items = options.filter((name) => !keyword || name.toLowerCase().includes(keyword));
      if (!options.length) {
        list.innerHTML = '<div class="combo-empty">' + esc(opts.empty || '还没有列表') + '</div>';
      } else if (!items.length) {
        list.innerHTML = '<div class="combo-empty">没有匹配的模型；可以直接手动输入完整模型名</div>';
      } else {
        list.innerHTML = items.map((name) =>
          '<div class="combo-item" data-model="' + esc(name) + '">' + esc(name) + '</div>').join('');
        list.querySelectorAll('[data-model]').forEach((node) => {
          node.addEventListener('mousedown', (event) => {
            event.preventDefault();               // 防止 input 失焦导致列表先关闭
            input.value = node.dataset.model;
            if (opts.onSelect) opts.onSelect();
            combo.hide();
          });
        });
      }
      list.classList.remove('hidden');
    },
    show() { combo.render(input.value); }
  };
  if (toggle) {
    toggle.addEventListener('click', (event) => {
      event.preventDefault();
      if (list.classList.contains('hidden')) combo.show(); else combo.hide();
    });
  }
  input.addEventListener('focus', combo.show);
  input.addEventListener('input', combo.show);
  input.addEventListener('keydown', (event) => { if (event.key === 'Escape') combo.hide(); });
  document.addEventListener('click', (event) => {
    if (!event.target.closest || !event.target.closest(opts.root)) combo.hide();
  });
  return combo;
}

function initCombos() {
  COMBO_MAIN = buildCombo({
    root: '.combo',
    input: 'llm-model', list: 'llm-model-list', toggle: 'llm-model-toggle',
    options: () => MODEL_OPTIONS,
    empty: '还没有模型列表，先点「拉取可用模型」'
  });
  COMBO_WIZARD = buildCombo({
    root: '#wizard .combo',
    input: 'wizard-model', list: 'wizard-model-list', toggle: 'wizard-model-toggle',
    onSelect: resetWizardTest,
    options: () => WIZARD_MODEL_OPTIONS,
    empty: '先点「拉取可用模型」'
  });
}

function hideModelList() { if (COMBO_MAIN) COMBO_MAIN.hide(); }
function renderModelList(filter) { if (COMBO_MAIN) COMBO_MAIN.render(filter); }

async function pullModels() {
  // 仅内置本机地址允许无密钥读取模型列表，地址和协议由服务端再次核对。
  const typedKey = $('llm-key').value.trim();
  const savedKey = !!(CURRENT_CONFIG && CURRENT_CONFIG.llm
    && CURRENT_CONFIG.llm.key && CURRENT_CONFIG.llm.key.set);
  if (!typedKey && !savedKey && !localWithoutKey(currentPreset(), $('llm-base').value)) {
    $('llm-model-note').innerHTML = '还无法拉取：<b>请先在上面粘贴 API Key</b>，'
      + '再点「拉取可用模型」（换服务商或 Base URL 时要重新粘贴一次）。';
    $('llm-key').focus();
    toast('请先填写并保存 API Key', 'error');
    return;
  }

  const button = $('llm-models');
  const request = ++modelRequests.llm;
  setButton(button, '拉取中…', 'i-refresh', true);
  try {
    // 输入框为空时，服务端会自动用已保存的 Key
    const result = await api('/api/config/models', { method: 'POST', body: llmPayload() });
    if (request !== modelRequests.llm) return;
    if (!result.ok) {
      MODEL_OPTIONS = [];
      const message = String(result.error || '未知原因');
      // 带上程序实际请求的地址：地址没生效（比如填了没保存、或服务商选错）时，
      // 用户一眼就能看出打的不是自己填的那个，而不用猜上游为什么报错。
      const where = result.endpoint ? '（请求地址 ' + result.endpoint + '）' : '';
      $('llm-model-note').textContent = '拉取失败：' + message + where + '　（也可以手动填写模型名）';
      if (/401|密钥|未授权/.test(message)) {
        $('llm-key').focus();
      }
      toast('拉取模型列表失败', 'error');
      return;
    }
    MODEL_OPTIONS = result.models || [];
    $('llm-model-note').innerHTML = '已拉取 <b>' + MODEL_OPTIONS.length
      + '</b> 个可用模型，点输入框或右侧箭头选择。';
    // 不自动选中第一个：模型名由用户确认，避免选到不合适的模型
    renderModelList('');
    toast('拉取到 ' + MODEL_OPTIONS.length + ' 个模型', 'ok');
  } catch (error) {
    if (request !== modelRequests.llm) return;
    $('llm-model-note').textContent = '拉取失败：' + describeError(error);
    toast('拉取模型列表失败', 'error');
  } finally {
    if (request === modelRequests.llm) setButton(button, '拉取可用模型', 'i-refresh', false);
  }
}

/* ------------------------------------------------------------------ */
/* 设置                                                                */
/* ------------------------------------------------------------------ */

// 只记录表单回填后的值，密钥输入框在记录前已清空。重新切回设置时据此识别未保存的整组草稿。
const cleanForms = {};
const credentialForms = { llm: llmPayload, search: searchPayload };
const pendingKeys = { llm: ['llm-key'], search: ['search-bocha', 'search-tavily', 'search-serper'] };
let configRead = 0;

function fillConfig(config, saved = null, submittedForms = {}) {
  const full = !saved || !CURRENT_CONFIG;
  if (full) {
    CURRENT_CONFIG = config;
  } else {
    // 不同分区的保存可能交错完成。旧响应中的无关分区不能覆盖刚刚保存的设置。
    for (const section of Object.keys(saved)) CURRENT_CONFIG[section] = config[section];
  }
  function refreshForm(section) {
    if (!full && !saved[section]) return false;
    // 首次读取也可能迟于用户输入。不能把草稿里的 Key 单独搬到服务端返回的地址。
    if (!submittedForms[section] && pendingKeys[section].some(id => $(id).value)) return false;
    const before = submittedForms[section] || cleanForms[section];
    return !before || JSON.stringify(credentialForms[section]()) === before;
  }

  $('llm-clear-key').disabled = !CURRENT_CONFIG?.llm?.key?.set;
  if (refreshForm('llm')) {
    const llm = config.llm || {};
    resetModelOptions('llm');
    const presetId = llm.preset || 'custom';
    $('llm-preset').value = PROVIDER_MAP[presetId] ? presetId : 'custom';
    applyPreset(true);                     // 只刷新说明文字，不覆盖已保存的值
    $('llm-base').value = llm.base_url || '';
    $('llm-model').value = llm.model || '';
    $('llm-key').value = '';
    $('llm-temp').value = llm.temperature;
    $('llm-maxtokens').value = llm.max_tokens;
    $('llm-timeout').value = llm.timeout;
    const keyInfo = llm.key || {};
    $('llm-key-state').textContent = keyInfo.set
      ? ('已保存 Key：' + keyInfo.preview + '（留空保存表示不修改）')
      : (localWithoutKey(currentPreset(), $('llm-base').value) ? '默认本机地址可留空 Key。' : '尚未保存 API Key');
    cleanForms.llm = JSON.stringify(llmPayload());
  }

  if (refreshForm('search')) {
    const search = config.search || {};
    $('search-provider').value = search.provider || 'bocha';
    $('search-bocha').value = '';
    $('search-tavily').value = '';
    $('search-serper').value = '';
    $('search-max').value = search.max_results;
    $('search-fallback').checked = !!search.free_fallback;
    $('search-bocha').placeholder = (search.bocha_key && search.bocha_key.set) ? ('已保存：' + search.bocha_key.preview + '（留空不变）') : '留空表示不修改';
    $('search-tavily').placeholder = (search.tavily_key && search.tavily_key.set) ? ('已保存：' + search.tavily_key.preview + '（留空不变）') : '留空表示不修改';
    $('search-serper').placeholder = (search.serper_key && search.serper_key.set) ? ('已保存：' + search.serper_key.preview + '（留空不变）') : '留空表示不修改';
    cleanForms.search = JSON.stringify(searchPayload());
  }

  if (full || saved.answer) {
    const answer = config.answer || {};
    $('answer-auto-web').checked = !!answer.auto_web;
    const chatWeb = $('allow-web');
    if (chatWeb.checked === CHAT_WEB_DEFAULT) chatWeb.checked = !!answer.auto_web;
    CHAT_WEB_DEFAULT = !!answer.auto_web;
    $('answer-threshold').value = answer.web_trigger_score;
    $('answer-maxpages').value = answer.max_web_pages;
  }

  if (full || saved.kb) {
    const kb = config.kb || {};
    $('kb-topk').value = kb.top_k;
    $('kb-chunksize').value = kb.chunk_size;
    $('kb-overlap').value = kb.chunk_overlap;
  }

  const auto = config.auto_update || {};
  if (full || saved.auto_update) fillOfficialMode(auto);
  if (full || saved.auto_update?.extract_with_model !== undefined) $('topic-model').checked = auto.extract_with_model !== false;
  if (full || saved.auto_update?.enabled !== undefined) {
    $('auto-enabled').checked = !!auto.enabled;
    $('update-enabled').checked = !!auto.enabled;
  }
  if (full || saved.auto_update?.interval_hours !== undefined) {
    $('auto-startup').checked = !!auto.on_startup;
    $('auto-interval').value = auto.interval_hours;
    $('auto-maxpages').value = auto.max_pages_per_run;
    $('auto-maxtopics').value = auto.max_topics_per_run;
  }
  if (full || saved.auto_update?.blocked_domains !== undefined) {
    const blocked = auto.blocked_domains || [];
    $('blocked-domains').value = blocked.join('\n');
    $('blocked-count').textContent = blocked.length;
  }

  if (full || saved.quality) {
    const q = config.quality || {};
    $('q-boilerplate').checked = q.filter_boilerplate !== false;
    $('q-foreign').checked = q.reject_foreign_games !== false;
    $('q-official').checked = q.official_priority !== false;
    $('q-minchars').value = q.min_page_chars;
    $('q-density').value = q.min_info_density;
  }

  if (full || saved.ui) {
    const ui = config.ui || {};
    paintAppearance(ui);
    applyTheme(ui.theme || 'dark', false);
    applyWallpaper(ui);
  }
}

async function loadConfig() {
  const readId = ++configRead;
  try {
    const config = await api('/api/config');
    if (readId !== configRead) return;
    fillConfig(config);
    // 配置文件损坏时后端会在 _notice 里带一条人话说明（见 config.py 的 load_warning）：
    // 要么「已用备份恢复」，要么「已重置为默认设置，请重新填写密钥」。
    // 只在读取配置时提示：保存后也会走 fillConfig，但那时用户已经知道了。
    if (config._notice) toast(config._notice, 'error');
  }
  catch (error) { toast('读取设置失败：' + describeError(error), 'error'); }
}

async function saveConfig(payload, message) {
  // 若保存的请求还在路上，用户可能已经开始编辑下一份草稿。
  const submittedForms = {};
  for (const [section, read] of Object.entries(credentialForms)) {
    // 向导提交的是独立的差量配置，不能当作同时提交了设置页上另一份未完成的草稿。
    if (!payload[section]) continue;
    const submitted = JSON.stringify(payload[section]);
    if (submitted === JSON.stringify(read())) submittedForms[section] = submitted;
  }
  try {
    const result = await api('/api/config', { method: 'POST', body: payload });
    configRead++;
    fillConfig(result.config, payload, submittedForms);
    toast(message || '已保存', 'ok');
    loadState();
    return true;
  } catch (error) {
    toast('保存失败：' + describeError(error), 'error');
    return false;
  }
}

function llmPayload() {
  const preset = currentPreset();
  const payload = {
    preset: $('llm-preset').value,
    provider: preset ? preset.protocol : 'openai',
    base_url: $('llm-base').value.trim(),
    model: $('llm-model').value.trim(),
    temperature: numberValue('llm-temp', 0.3),
    max_tokens: Math.round(numberValue('llm-maxtokens', 3000)),
    timeout: Math.round(numberValue('llm-timeout', 120))
  };
  const key = $('llm-key').value.trim();
  if (key) payload.api_key = key;
  if (!key && localWithoutKey(preset, payload.base_url)) payload.local_no_key = true;
  else if (CURRENT_CONFIG?.llm?.local_no_key) payload.local_no_key = false;
  return payload;
}

function searchPayload() {
  const payload = {
    provider: $('search-provider').value,
    max_results: Math.round(numberValue('search-max', 8)),
    free_fallback: $('search-fallback').checked
  };
  if ($('search-bocha').value) payload.bocha_key = $('search-bocha').value.trim();
  if ($('search-tavily').value) payload.tavily_key = $('search-tavily').value.trim();
  if ($('search-serper').value) payload.serper_key = $('search-serper').value.trim();
  return payload;
}

function miscPayload() {
  return {
    answer: {
      auto_web: $('answer-auto-web').checked,
      web_trigger_score: numberValue('answer-threshold', 0.35),
      max_web_pages: Math.round(numberValue('answer-maxpages', 4))
    },
    kb: {
      top_k: Math.round(numberValue('kb-topk', 8)),
      chunk_size: Math.round(numberValue('kb-chunksize', 700)),
      chunk_overlap: Math.round(numberValue('kb-overlap', 100))
    },
    auto_update: {
      enabled: $('auto-enabled').checked,
      on_startup: $('auto-startup').checked,
      interval_hours: numberValue('auto-interval', 24),
      max_pages_per_run: Math.round(numberValue('auto-maxpages', 25)),
      max_topics_per_run: Math.round(numberValue('auto-maxtopics', 6))
    },
    quality: {
      filter_boilerplate: $('q-boilerplate').checked,
      reject_foreign_games: $('q-foreign').checked,
      official_priority: $('q-official').checked,
      min_page_chars: Math.round(numberValue('q-minchars', 150)),
      min_info_density: numberValue('q-density', 0.35)
    }
  };
}

/** 保存来源黑名单：一行一个，后端会自动提取域名 */
async function saveBlockedDomains() {
  const lines = $('blocked-domains').value
    .split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  // 只发这一个请求：saveConfig 成功时内部已经用服务端返回的 config 调过 fillConfig。
  // 原先是「先弹『已保存』再发第二个 GET 刷新表单」，第二个请求失败时
  // 用户已经被告知保存成功，而表单显示的还是旧值。
  await saveConfig({ auto_update: { blocked_domains: lines } }, '来源黑名单已保存');
}

/* ------------------------------------------------------------------ */
/* 关于                                                                */
/* ------------------------------------------------------------------ */

function renderAbout() {
  if (!APP_STATE || !APP_STATE.paths) return;
  $('browser-exit').classList.toggle('hidden', !APP_STATE.browser_mode);
  const paths = APP_STATE.paths;
  const rows = [
    ['程序版本', 'v' + APP_STATE.version],
    ['运行方式', paths.frozen ? '打包 exe' : '源码运行'],
    ['数据模式', paths.portable ? '便携模式（跟随 exe 目录）' : '用户目录模式'],
    ['数据目录', paths.data_dir],
    ['配置文件', paths.config],
    ['知识库', paths.database],
    ['日志目录', paths.logs],
    ['全文检索', APP_STATE.stats && APP_STATE.stats.fts_enabled ? 'SQLite FTS5 已启用' : '已降级为 LIKE 扫描']
  ];
  $('about-paths').innerHTML = rows.map((pair) =>
    '<div class="k">' + esc(pair[0]) + '</div><div class="v">' + esc(pair[1]) + '</div>').join('');
  renderSeedImport();
}

function renderSeedImport() {
  const state = APP_STATE && APP_STATE.seed_import;
  const status = $('seed-import-status');
  const button = $('seed-retry');
  const loading = seedRetrying || (state && state.status === 'running');
  const failed = state && state.status === 'failed';
  const message = loading ? '正在重新导入内置资料…'
    : failed ? '内置资料导入未完成。可以重试导入。'
    : state && state.status === 'restored' ? '正在使用恢复的旧快照。可到资料维护核对内置资料。'
    : state && state.status === 'ready' ? '内置资料已就绪' : '';
  if (status.textContent !== message) status.textContent = message;
  if (!loading && !failed && document.activeElement === button) status.focus();
  button.classList.toggle('hidden', !loading && !failed);
  button.disabled = !!loading;
  button.setAttribute('aria-busy', String(!!loading));
}

async function retrySeedImport() {
  if (seedRetrying) return;
  seedRetrying = true;
  renderSeedImport();
  try {
    const status = await api('/api/kb/seed/retry', { method: 'POST' });
    if (APP_STATE) APP_STATE.seed_import = status;
    if (status.status === 'ready') {
      await loadPlayer();
      renderStarterAsks();
      $('seed-import-status').focus();
      toast('内置资料已就绪', 'ok');
    }
    await loadState('user');
  } catch (error) {
    toast('无法重试导入，请刷新后再试', 'error');
  } finally {
    seedRetrying = false;
    renderSeedImport();
  }
}

/* ------------------------------------------------------------------ */
/* 首次使用向导                                                        */
/* ------------------------------------------------------------------ */

let WIZARD_STEP = 1;
let WIZARD_FIRST_RUN = false;
let WIZARD_SAVING = false;
const WIZARD_MAX_STEP = 4;
let WIZARD_OPENER = null;      // 关闭向导后把焦点还给打开它的按钮

/**
 * 向导是 aria-modal 对话框，就得真的把背景挡在键盘之外，否则 Tab 会走到遮罩后面。
 *
 * #wizard 本身就在 #app 里面（见 index.html），所以**不能给 #app 加 inert**，
 * 那会把向导自己也冻住——界面看着正常，鼠标点哪儿都没反应，JS 调用却还有效。
 * 只给 #app 里除向导/提示条之外的兄弟节点加 inert。
 */
function wizardSetBackgroundInert(inert) {
  const app = $('app');
  if (!app) return;
  const wizard = $('wizard');
  Array.prototype.forEach.call(app.children, (el) => {
    if (el === wizard || el.id === 'toast') return;   // 对话框与提示条必须保持可交互/可播报
    if (inert) el.setAttribute('inert', '');
    else el.removeAttribute('inert');
  });
}

/**
 * 对话框内的 Tab 循环。inert 只管得住 #app 的子节点，管不住浏览器
 * 把焦点交给地址栏/别的顶层节点；把 Tab 圈在向导里是 aria-modal 的应有之义。
 */
const WIZARD_FOCUSABLE = 'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function wizardTrapTab(event) {
  const wizard = $('wizard');
  if (!wizard || wizard.classList.contains('hidden')) return;
  const items = Array.prototype.filter.call(wizard.querySelectorAll(WIZARD_FOCUSABLE), (el) => {
    // 只算当前这一屏（步骤面板是切换显示，隐藏面板里的控件不该进循环）
    return el.offsetParent !== null || el === document.activeElement;
  });
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  if (event.shiftKey && (document.activeElement === first || !wizard.contains(document.activeElement))) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

function wizardOpen(firstRun) {
  WIZARD_FIRST_RUN = firstRun === true;
  // 自动弹出（maybeShowWizard）时没有触发元素，此时不记 opener，关闭后焦点落在 body
  const active = document.activeElement;
  WIZARD_OPENER = (active && active !== document.body && $('app') && $('app').contains(active))
    ? active
    : null;
  $('wizard').classList.remove('hidden');
  wizardSetBackgroundInert(true);
  const llm = (CURRENT_CONFIG && CURRENT_CONFIG.llm) || {};
  const provider = $('wizard-provider');
  if (provider && llm.preset) {
    provider.value = llm.preset;
  }

  // 「重新打开向导」时把已有的模型名与 Key 状态回显出来，方便在原值上改
  wizardSyncProvider();
  if (WIZARD_FIRST_RUN) wizardIntro();
  else wizardSetup();
}

function wizardIntro() {
  $('wizard-setup').classList.add('hidden');
  $('wizard-intro').classList.remove('hidden');
  $('wizard').setAttribute('aria-labelledby', 'wizard-intro-title');
  $('wizard-skip').focus();
}

function wizardSetup() {
  $('wizard-intro').classList.add('hidden');
  $('wizard-setup').classList.remove('hidden');
  $('wizard').setAttribute('aria-labelledby', 'wizard-title');
  wizardShowStep(1);
}

function wizardClose(focusQuestion) {
  $('wizard').classList.add('hidden');
  wizardSetBackgroundInert(false);
  if (WIZARD_OPENER && document.contains(WIZARD_OPENER)) WIZARD_OPENER.focus();
  else if (focusQuestion) $('question').focus();
  WIZARD_OPENER = null;
  $('wizard-key').value = '';
  resetModelOptions('wizard');
}

async function wizardUseOffline() {
  return wizardUseLocal(false);
}

async function wizardUseLocal(follow) {
  if (WIZARD_SAVING) return;
  WIZARD_SAVING = true;
  try {
    const ok = await saveConfig({
      answer: { auto_web: false }, auto_update: { enabled: false, official_watch: false, official_sync: follow },
      ui: { wizard_done: true }
    }, follow ? '已开启官网跟进，可以先用本机资料提问' : '已进入离线检索，可以开始提问');
    if (!ok) return;
    $('allow-web').checked = false;
    wizardClose(true);
  } finally {
    WIZARD_SAVING = false;
  }
}

function wizardCancel() {
  if (WIZARD_SAVING) return;
  if (WIZARD_FIRST_RUN && $('wizard-intro').classList.contains('hidden')) wizardIntro();
  else if (WIZARD_FIRST_RUN) wizardUseOffline();
  else wizardClose(false);
}

function wizardShowStep(step) {
  WIZARD_STEP = Math.min(Math.max(step, 1), WIZARD_MAX_STEP);
  document.querySelectorAll('#wizard .wizard-step').forEach((el) => {
    const n = Number(el.dataset.step);
    const done = n < WIZARD_STEP;
    el.classList.toggle('active', n === WIZARD_STEP);
    el.classList.toggle('done', done);
    el.setAttribute('aria-current', n === WIZARD_STEP ? 'step' : 'false');
    // 只允许往回跳：往前跳会跳过还没填的步骤
    if (done) {
      el.setAttribute('role', 'button');
      el.setAttribute('tabindex', '0');
      el.title = '回到这一步修改';
    } else {
      el.removeAttribute('role');
      el.removeAttribute('tabindex');
      el.removeAttribute('title');
    }
  });
  document.querySelectorAll('#wizard .wizard-pane').forEach((el) => {
    el.classList.toggle('hidden', Number(el.dataset.pane) !== WIZARD_STEP);
  });
  const last = WIZARD_STEP >= WIZARD_MAX_STEP;
  setButton($('wizard-next'), last ? '保存配置' : '下一步', last ? 'i-check' : '', false);
  $('wizard-test').classList.toggle('hidden', WIZARD_STEP !== WIZARD_MAX_STEP);
  $('wizard-back').classList.toggle('hidden', WIZARD_STEP === 1);
  $('wizard-back').disabled = WIZARD_STEP === 1;
  // 进入某一步就把焦点放到这一步的第一个控件：向导是模态框，
  // 焦点必须留在里面（配合 wizardSetBackgroundInert 把背景挡在 Tab 之外）。
  const pane = document.querySelector('#wizard .wizard-pane[data-pane="' + WIZARD_STEP + '"]');
  const first = pane && pane.querySelector('select, input, textarea, button');
  if (first && typeof first.focus === 'function') {
    try { first.focus(); } catch (error) { /* 不可聚焦时忽略：inert 已经把背景挡住了 */ }
  }
}

function wizardBack() {
  if (!WIZARD_SAVING && WIZARD_STEP > 1) wizardShowStep(WIZARD_STEP - 1);
}

function wizardSyncProvider() {
  const preset = PROVIDER_MAP[$('wizard-provider').value] || null;
  if (!preset) return;
  $('wizard-provider-note').innerHTML = esc(preset.note || '')
    + '　协议：' + esc(PROTOCOL_LABELS[preset.protocol] || preset.protocol)
    + (preset.docs ? '　' + linkOrText(preset.docs, '服务商说明 →') : '');

  const llm = (CURRENT_CONFIG && CURRENT_CONFIG.llm) || {};
  const same = llm.preset === preset.id;
  $('wizard-base').value = same && llm.base_url ? llm.base_url : preset.base_url || '';
  $('wizard-model').value = same ? llm.model || '' : '';
  $('wizard-key').value = '';
  $('wizard-key').placeholder = same && llm.key && llm.key.set ? '已保存 ' + (llm.key.preview || '') + '，留空沿用' : '输入所选服务的 Key';
  $('wizard-key-note').textContent = !same && llm.key && llm.key.set
    ? '你更换了服务商，请填写该服务的 Key。' : preset.note || '';
  if (localWithoutKey(preset, $('wizard-base').value)) {
    $('wizard-key').placeholder = '默认本机地址可留空，直接下一步';
    $('wizard-key-note').textContent = localKeyHint();
  }
  resetModelOptions('wizard');
}

function wizardPayload() {
  const preset = PROVIDER_MAP[$('wizard-provider').value];
  const payload = {
    preset: preset.id, provider: preset.protocol,
    base_url: $('wizard-base').value.trim(), model: $('wizard-model').value.trim()
  };
  const key = $('wizard-key').value.trim();
  if (key) payload.api_key = key;
  if (!key && localWithoutKey(preset, payload.base_url)) payload.local_no_key = true;
  else if (CURRENT_CONFIG?.llm?.local_no_key) payload.local_no_key = false;
  return payload;
}

async function wizardNext() {
  if (WIZARD_SAVING) return;
  if (WIZARD_STEP === 1 && !$('wizard-base').value.trim()) {
    toast('请填写模型服务地址', 'error');
    $('wizard-base').focus();
    return;
  }
  if (WIZARD_STEP === 3 && !$('wizard-model').value.trim()) {
    toast('请选择或填写模型名', 'error');
    $('wizard-model').focus();
    return;
  }
  if (WIZARD_STEP < WIZARD_MAX_STEP) {
    wizardShowStep(WIZARD_STEP + 1);
    if (WIZARD_STEP === WIZARD_MAX_STEP) await wizardTest();
    return;
  }
  WIZARD_SAVING = true;
  try {
    const draft = wizardPayload();
    const saved = CURRENT_CONFIG.llm || {};
    // 保存密钥或改变目标时，连同用户刚刚确认的完整地址一起提交。
    const target = ['preset', 'provider', 'base_url'];
    const includeTarget = draft.api_key || target.some(key => draft[key] !== saved[key]);
    for (const key of Object.keys(draft)) {
      if (includeTarget && target.includes(key)) continue;
      if (draft[key] === saved[key]) delete draft[key];
    }
    if (await saveConfig({ llm: draft, ui: { wizard_done: true } }, '模型配置已保存')) {
      wizardClose(true);
    }
  } finally {
    WIZARD_SAVING = false;
  }
}

async function wizardTest() {
  const request = ++wizardTestId;
  const box = $('wizard-result');
  box.textContent = '正在测试…';
  try {
    const result = await api('/api/config/test-llm', { method: 'POST', body: wizardPayload() });
    if (request !== wizardTestId) return;
    box.textContent = JSON.stringify(result, null, 2);
    if (result.ok) toast('连接成功', 'ok');
    else toast('连接失败：' + (result.error || '未知原因'), 'error');
  } catch (error) {
    if (request !== wizardTestId) return;
    box.textContent = describeError(error);
    toast('测试失败：' + describeError(error), 'error');
  }
}

async function wizardFetchModels() {
  const request = ++modelRequests.wizard;
  const button = $('wizard-fetch');
  setButton(button, '拉取中…', 'i-refresh', true);
  try {
    const result = await api('/api/config/models', { method: 'POST', body: wizardPayload() });
    if (request !== modelRequests.wizard) return;
    if (!result.ok) {
      WIZARD_MODEL_OPTIONS = [];
      $('wizard-model-note').textContent = '拉取失败：' + String(result.error || '未知原因')
        + '　（也可以手动填写模型名）';
      toast('拉取模型列表失败', 'error');
      return;
    }
    WIZARD_MODEL_OPTIONS = result.models || [];
    $('wizard-model-note').innerHTML = '已拉取 <b>' + WIZARD_MODEL_OPTIONS.length + '</b> 个模型，点输入框选择。';
    if (COMBO_WIZARD) COMBO_WIZARD.render('');
    toast('拉取到 ' + WIZARD_MODEL_OPTIONS.length + ' 个模型', 'ok');
  } catch (error) {
    if (request !== modelRequests.wizard) return;
    $('wizard-model-note').textContent = '拉取失败：' + describeError(error);
    toast('拉取模型列表失败', 'error');
  } finally {
    if (request === modelRequests.wizard) setButton(button, '拉取可用模型', 'i-refresh', false);
  }
}

/** 没配模型、且用户没关过向导时，首次打开自动弹出（只做引导，不阻塞任何功能） */
function maybeShowWizard() {
  if (!APP_STATE || APP_STATE.llm_ready) return;
  if (CURRENT_CONFIG && CURRENT_CONFIG.ui && CURRENT_CONFIG.ui.wizard_done) return;
  if (!$('wizard') || !$('wizard-provider')) return;
  if (!$('wizard-provider').options.length) return;      // 服务商预设还没加载出来
  wizardOpen(true);
}
