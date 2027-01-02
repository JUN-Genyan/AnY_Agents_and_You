// Room-specific model controls. Always display concrete resolved model and effort.
var tr = (zh, en) => (typeof window !== 'undefined' && typeof window.anyTr === 'function' ? window.anyTr(zh, en) : (typeof globalThis !== 'undefined' && typeof globalThis.anyTr === 'function' ? globalThis.anyTr(zh, en) : zh));
const EFFORT_LABELS = {none:'关闭', minimal:'最低', low:'低', medium:'中', high:'高', xhigh:'很高', max:'最高'};
function effortLabel(level) {
  const en = {none:'Off', minimal:'Minimal', low:'Low', medium:'Medium', high:'High', xhigh:'Very High', max:'Max'};
  return EFFORT_LABELS[level] ? tr(EFFORT_LABELS[level], en[level] || level) : level;
}
function localizeModelCatalogSource(source) {
  const enMap = {
    'CLI 模型查询': 'CLI model query',
    'Grok 模型缓存': 'Grok model cache',
    'OpenCode 配置与 CLI': 'OpenCode config & CLI',
    '本机 OpenCode 配置': 'Local OpenCode config',
    '接入配置': 'Connection config',
    '已保存模型索引': 'Saved model catalog',
  };
  if (!source) return tr('接入配置', 'Connection config');
  const isEn = typeof window !== 'undefined' && typeof window.anyIsEn === 'function' && window.anyIsEn();
  return isEn ? (enMap[source] || source) : source;
}
function modelApplicationLabel(info) {
  const hasModels = Array.isArray(info.models) && info.models.length > 0;
  if (!hasModels && !activeModelId(info) && info.apply_status === 'applied') {
    return tr('使用执行端默认模型（未获取模型索引）', 'Using endpoint default (model catalog unavailable)');
  }
  const labels={pending:tr('已选择，待下一轮应用','Selected — applies on next turn'),applied:tr('执行端已接受设置','Accepted by endpoint'),failed:tr('设置应用失败','Failed to apply setting'),read_only:tr('桌面只读回报','Read-only report from desktop')};
  let text=labels[info.apply_status] || tr('尚未确认应用','Not yet confirmed');
  if(info.observed && info.observed.model)text+=tr(' · 实际回报：',' · Reported: ')+modelOptionLabel(info, info.observed.model)+(info.observed.effort?' / '+info.observed.effort:'');
  if(info.apply_error)text+=' · '+info.apply_error;
  return text;
}
function modelCatalogLabel(info) {
  return tr('索引来源：','Catalog source: ')+localizeModelCatalogSource(info.source)+(info.checked_at?' · '+new Date(info.checked_at*1000).toLocaleString():'')+(info.stale?tr(' · 已过期，保留上次列表',' · Stale, showing cached list'):'')+(info.error?' · '+info.error:'');
}
function modelOptionLabel(info, value) {
  const labels = (info && info.model_labels) || {};
  if (labels[value]) return labels[value];
  const base = String(value || '').replace(/-(extra-high|xhigh|high|medium|low|max|minimal|none)$/i, '');
  if (base && base !== value && labels[base]) return labels[base];
  return value;
}
function modelEfforts(info, model) {
  const key = model || (info && (info.effective_model || info.default_model)) || '';
  const catalog = (info && info.efforts_by_model) || {};
  return Object.prototype.hasOwnProperty.call(catalog, key) ? catalog[key] : ((info && info.efforts) || []);
}
function activeModelId(info) {
  if (!info) return '';
  return info.model || info.effective_model || info.default_model || (info.observed && info.observed.model) || (info.models && info.models[0]) || '';
}
function activeEffortId(info, modelId) {
  if (!info) return '';
  const choices = modelEfforts(info, modelId || activeModelId(info));
  if (!choices.length) return '';
  const raw = info.effort || info.effective_effort || info.default_effort || (info.observed && info.observed.effort) || '';
  if (raw && choices.includes(raw)) return raw;
  return choices.includes('medium') ? 'medium' : choices[0];
}
function roomModelSummary(info) {
  if (!info) return tr('未获取模型索引','Model catalog unavailable');
  if (info.label && info.label !== '未获取模型索引') return info.label;
  const m = activeModelId(info);
  if (!m) return tr('未获取模型索引','Model catalog unavailable');
  const name = modelOptionLabel(info, m);
  const e = activeEffortId(info, m);
  return e ? (name + ' · ' + e) : name;
}
function inheritMsModelText(info) {
  const m = activeModelId(info);
  return m ? modelOptionLabel(info, m) : tr('未获取模型索引','Model catalog unavailable');
}
function modelSettingsMarkup(info, busy) {
  const supported = info.model_supported !== false;
  const rawModels = Array.isArray(info.models) ? info.models : [];
  const active = activeModelId(info);
  const custom = !!info.model && !rawModels.includes(info.model);
  const models = (!custom && active && !rawModels.includes(active)) ? [active, ...rawModels] : rawModels;
  const selectOptions = models.length
    ? models.map(value => '<option value="' + esc(value) + '"' + (!custom && value === active ? ' selected' : '') + '>' + esc(modelOptionLabel(info, value)) + '</option>').join('')
    : '<option value="" disabled' + (custom ? '' : ' selected') + '>' + tr('暂无模型索引','Model catalog unavailable') + '</option>';
  return '<section id="modelSettings"><h3>' + tr('模型与思考强度','Model & Reasoning Effort') + (typeof helpTip === 'function' ? helpTip('models-skills') : '') + '</h3><p class="hint" id="mCurrent">' + tr('当前：','Current: ')
    + esc(roomModelSummary(info)) + '</p>'
    + (info.note ? '<p class="hint">' + esc(info.note) + '</p>' : '')
    + '<p class="hint" id="mApplyStatus">'+esc(modelApplicationLabel(info))+'</p><p class="hint" id="mCatalogStatus">'+esc(modelCatalogLabel(info))+'</p><button type="button" id="mRefreshCatalog"'+(busy?' disabled':'')+'>'+tr('刷新模型索引','Refresh Model Catalog')+'</button>'
    + (supported ? '<label>' + tr('模型','Model') + '<select id="mModelChoice"' + (busy ? ' disabled' : '') + '>'
      + selectOptions
      + '<option value="__custom__"' + (custom ? ' selected' : '') + '>' + tr('自定义模型 ID…','Custom model ID…') + '</option></select></label>'
      + '<label id="mCustomModel"' + (custom ? '' : ' hidden') + '>' + tr('模型 ID','Model ID') + '<input class="mi" id="mModel" placeholder="' + esc(tr('填写此 Agent 支持的模型 ID','Enter a model ID supported by this agent')) + '" value="' + esc(active)
      + '"' + (busy ? ' disabled' : '') + '></label>' : '')
    + (info.effort_supported !== false && (info.effort_supported || (info.efforts || []).length)
      ? '<label>' + tr('思考强度','Reasoning Effort') + '<select id="mEffort"' + (busy ? ' disabled' : '') + '></select></label><p class="hint" id="mEffortHint"></p>'
      : '<p class="hint">' + tr('当前接入未提供 effort 设置接口。','This connection does not expose a reasoning effort setting.') + '</p>')
    + (supported || info.effort_supported ? '<div class="btns"><button type="button" class="pri" id="mSave" disabled>' + tr('保存设置','Save') + '</button><button type="button" id="mReset"' + (busy ? ' disabled' : '') + '>' + tr('重置为接入配置','Reset to Default') + '</button></div>' : '')
    + '<p class="hint" id="mHint" role="status" aria-live="polite">' + (busy ? tr('运行中锁定，空闲后解锁。','Locked while busy.') : '') + '</p></section>';
}
const _autoRefreshedCatalogs = new Set();
function bindModelSettings(ai, info, busy) {
  bindModelCatalogRefresh(ai,info,busy);
  const box = document.getElementById('modelSettings');
  const model = document.getElementById('mModel'), effort = document.getElementById('mEffort');
  const choice = document.getElementById('mModelChoice'), custom = document.getElementById('mCustomModel');
  const save = document.getElementById('mSave'), reset = document.getElementById('mReset');
  if (!box || !save) return;
  const rid = RID, url = api('models');
  let saving = false, isBusy = !!busy;
  let initModel = activeModelId(info);
  let initEffort = activeEffortId(info, initModel);
  let resetRequested = false;
  if (model && !model.value && initModel) model.value = initModel;
  const current = () => RID === rid && document.getElementById('modelSettings') === box;
  const hint = message => { if (current()) document.getElementById('mHint').textContent = message; };
  const dirty = () => {
    const curM = model ? model.value.trim() : '';
    const curE = effort ? effort.value : '';
    if (resetRequested && (info.model || info.effort)) return true;
    return curM !== initModel || curE !== initEffort;
  };
  const applyLockState = () => {
    const refreshBtn = document.getElementById('mRefreshCatalog');
    if (refreshBtn) refreshBtn.disabled = isBusy || saving;
    if (reset) reset.disabled = isBusy || saving;
    if (choice) choice.disabled = isBusy || saving;
    if (model) model.disabled = isBusy || saving;
    if (effort) effort.disabled = isBusy || saving || !modelEfforts(info, model ? model.value.trim() : '').length;
    save.disabled = isBusy || saving || !dirty();
  };
  const update = () => { save.disabled = isBusy || saving || !dirty(); };
  if (isBusy && typeof setInterval === 'function') {
    const watch = setInterval(() => {
      if (!current()) { clearInterval(watch); return; }
      const x = typeof S !== 'undefined' && S && S.ais && S.ais[ai];
      const stillBusy = !!(x && (x.busy || (S.running || []).includes(ai) || (S.running || []).includes('compact:' + ai)));
      if (!stillBusy) {
        isBusy = false;
        clearInterval(watch);
        applyLockState();
        hint(tr('AI 已空闲，现在可以直接修改并保存。','AI is now idle — you can edit and save settings.'));
        const execBtn = document.getElementById('executionSwitch');
        if (execBtn) execBtn.disabled = false;
        const resetSessionBtn = document.getElementById('aReset');
        if (resetSessionBtn && !(x && x.handed_off)) resetSessionBtn.disabled = false;
      }
    }, 1000);
    if (watch && typeof watch.unref === 'function') watch.unref();
  }
  const renderEfforts = value => {
    if (!effort) return;
    const choices = modelEfforts(info, model ? model.value.trim() : '');
    if (!choices.length) {
      effort.innerHTML = '<option value="">' + tr('不支持思考强度','Effort not supported') + '</option>';
      effort.value = '';
      effort.disabled = true;
      document.getElementById('mEffortHint').textContent = tr('此模型未提供可选择的思考强度。','This model does not support selectable reasoning effort.');
      if (value) hint(tr('原来的思考强度不适用于此模型，已关闭；请保存设置。','Previous effort level is not supported by this model and has been cleared. Click Save to apply.'));
      return;
    }
    const fallback = (info.default_effort && choices.includes(info.default_effort))
      ? info.default_effort
      : (choices.includes('medium') ? 'medium' : choices[0]);
    const picked = choices.includes(value) ? value : fallback;
    effort.innerHTML = choices.map(item => '<option value="' + esc(item) + '"' + (item === picked ? ' selected' : '') + '>' + esc(effortLabel(item) + (effortLabel(item).toLowerCase() === item.toLowerCase() ? '' : ' · ' + item)) + '</option>').join('');
    effort.value = picked;
    effort.disabled = isBusy || saving;
    document.getElementById('mEffortHint').textContent = '';
    if (value && !choices.includes(value)) hint(tr('原来的思考强度不适用于此模型，已切换为 ','Previous effort level is not supported by this model; switched to ') + effortLabel(picked) + tr('；请保存设置。','. Click Save to apply.'));
  };
  renderEfforts(initEffort);
  if (model) model.oninput = () => { resetRequested = false; renderEfforts(effort ? effort.value : ''); update(); };
  if (choice) choice.onchange = () => {
    resetRequested = false;
    custom.hidden = choice.value !== '__custom__';
    model.value = custom.hidden ? choice.value : '';
    model.oninput();
    if (!custom.hidden) model.focus();
  };
  if (effort) effort.onchange = () => { resetRequested = false; update(); };
  reset.onclick = () => {
    const defM = info.default_model || (info.models && info.models[0]) || '';
    const defChoices = modelEfforts(info, defM);
    const defE = (info.default_effort && defChoices.includes(info.default_effort)) ? info.default_effort : (defChoices.includes('medium') ? 'medium' : (defChoices[0] || ''));
    resetRequested = true;
    if (model) model.value = defM;
    if (choice) {
      custom.hidden = true;
      choice.value = defM;
    }
    renderEfforts(defE);
    hint(tr('已切回当前接入配置，保存后生效。','Reset to connection defaults. Click Save to apply.'));
    update();
  };
  save.onclick = async () => {
    if (isBusy || saving || !dirty()) return;
    const selectedModel = resetRequested ? '' : (model ? model.value.trim() : '');
    const selectedEffort = resetRequested ? '' : (effort ? effort.value : '');
    saving = true; update(); reset.disabled = true; if (choice) choice.disabled = true; if (model) model.disabled = true; if (effort) effort.disabled = true;
    hint(tr('正在保存…','Saving…'));
    try {
      const [ok, data] = await post(url, {ai, model:selectedModel, effort:selectedEffort});
      if (!ok) throw Error(data.error || tr('保存失败，请重试','Save failed. Please retry.'));
      info.model = selectedModel; info.effort = selectedEffort;
      if(data.model)Object.assign(info,data.model);
      resetRequested = false;
      initModel = activeModelId(info);
      initEffort = activeEffortId(info, initModel);
      const application=document.getElementById('mApplyStatus');if(application && current())application.textContent=modelApplicationLabel(info);
      hint(tr('已保存，下一条消息使用新设置。','Saved. New settings take effect on the next message.'));
      if (current()) {
        try { await loadState(); }
        catch (error) { hint(tr('设置已保存，暂时无法刷新会话状态。','Saved, but could not refresh session state.')); }
        if (current()) {
          const latest = S && S.ais && S.ais[ai] && S.ais[ai].model;
          if (latest) document.getElementById('mCurrent').textContent = tr('当前设置：','Current: ') + roomModelSummary(latest) + tr(' · 仅此会话',' · This session only');
        }
      }
    } catch (error) { hint(error.message || tr('保存失败，请检查连接后重试。','Save failed. Check your connection and retry.')); }
    finally {
      saving = false;
      if (current()) { applyLockState(); }
    }
  };
  update();
  const autoKey = rid + ':' + ai;
  if (!isBusy && info.model_supported !== false && !info.checked_at && !(info.models || []).length && !_autoRefreshedCatalogs.has(autoKey)) {
    _autoRefreshedCatalogs.add(autoKey);
    const refreshBtn = document.getElementById('mRefreshCatalog');
    const catalogEl = document.getElementById('mCatalogStatus');
    if (catalogEl) catalogEl.textContent = tr('正在获取模型索引…','Fetching model catalog…');
    if (refreshBtn && typeof refreshBtn.onclick === 'function') refreshBtn.onclick();
  }
}
function bindModelCatalogRefresh(ai, info, busy) {
  const button=document.getElementById('mRefreshCatalog'),box=document.getElementById('modelSettings');
  if(!button || !box)return;
  const rid=RID;
  button.onclick=async()=>{
    if(busy || button.disabled)return;button.disabled=true;
    let rebuilt=false;
    try{
      const [ok,result]=await post('/api/r/'+encodeURIComponent(rid)+'/models/refresh',{ai});
      if(RID!==rid || document.getElementById('modelSettings')!==box)return;
      if(!ok)throw Error(result.error || tr('刷新失败','Refresh failed'));
      const next=result.model;Object.assign(info,next);
      const wrap=box.parentNode;
      if(wrap){
        rebuilt=true;
        box.outerHTML=modelSettingsMarkup(info,busy);
        bindModelSettings(ai,info,busy);
        return;
      }
      document.getElementById('mCatalogStatus').textContent=modelCatalogLabel(info);
      document.getElementById('mApplyStatus').textContent=modelApplicationLabel(info);
      const choice=document.getElementById('mModelChoice');
      if(choice){
        const active=activeModelId(info);
        const raw=Array.isArray(info.models)?info.models:[];
        const models=(active && !raw.includes(active))?[active,...raw]:raw;
        choice.innerHTML=(models.length?models.map(value=>'<option value="'+esc(value)+'">'+esc(modelOptionLabel(info, value))+'</option>').join(''):'<option value="" disabled>'+tr('暂无模型索引','Model catalog unavailable')+'</option>')+'<option value="__custom__">'+tr('自定义模型 ID…','Custom model ID…')+'</option>';
        choice.value=models.includes(active)?active:(active?'__custom__':'');
        const input=document.getElementById('mModel');if(input){input.value=active;if(input.oninput)input.oninput();}
      }
    }catch(error){if(RID===rid && document.getElementById('modelSettings')===box)document.getElementById('mCatalogStatus').textContent=error.message;}
    finally{if(!rebuilt && RID===rid && document.getElementById('modelSettings')===box)button.disabled=busy;}
  };
}

// Compatibility for workspace actions and shared state used by the other modules.
if (typeof window !== 'undefined' && globalThis === window) {
  Object.assign(window, {
    EFFORT_LABELS, effortLabel, modelOptionLabel, modelEfforts, modelSettingsMarkup, bindModelSettings
  });
}
