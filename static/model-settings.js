// Room-specific model controls. Always display concrete resolved model and effort.
const EFFORT_LABELS = {none:'关闭', minimal:'最低', low:'低', medium:'中', high:'高', xhigh:'很高', max:'最高'};
function modelApplicationLabel(info) {
  const labels={pending:'已选择，待下一轮应用',applied:'执行端已接受设置',failed:'设置应用失败',read_only:'桌面只读回报'};
  let text=labels[info.apply_status] || '尚未确认应用';
  if(info.observed && info.observed.model)text+=' · 实际回报：'+modelOptionLabel(info, info.observed.model)+(info.observed.effort?' / '+info.observed.effort:'');
  if(info.apply_error)text+=' · '+info.apply_error;
  return text;
}
function modelCatalogLabel(info) {
  return '索引来源：'+(info.source || '接入配置')+(info.checked_at?' · '+new Date(info.checked_at*1000).toLocaleString():'')+(info.stale?' · 已过期，保留上次列表':'')+(info.error?' · '+info.error:'');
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
  if (!info) return '未获取模型索引';
  if (info.label && info.label !== '未获取模型索引') return info.label;
  const m = activeModelId(info);
  if (!m) return '未获取模型索引';
  const name = modelOptionLabel(info, m);
  const e = activeEffortId(info, m);
  return e ? (name + ' · ' + e) : name;
}
function inheritMsModelText(info) {
  const m = activeModelId(info);
  return m ? modelOptionLabel(info, m) : '未获取模型索引';
}
function modelSettingsMarkup(info, busy) {
  const supported = info.model_supported !== false;
  const rawModels = Array.isArray(info.models) ? info.models : [];
  const active = activeModelId(info);
  const custom = !!info.model && !rawModels.includes(info.model);
  const models = (!custom && active && !rawModels.includes(active)) ? [active, ...rawModels] : rawModels;
  const selectOptions = models.length
    ? models.map(value => '<option value="' + esc(value) + '"' + (!custom && value === active ? ' selected' : '') + '>' + esc(modelOptionLabel(info, value)) + '</option>').join('')
    : '<option value="" disabled' + (custom ? '' : ' selected') + '>未获取到模型索引（请点上方刷新）</option>';
  return '<section id="modelSettings"><h3>模型与思考强度</h3><p class="hint" id="mCurrent">当前设置：'
    + esc(roomModelSummary(info)) + ' · 仅此会话</p>'
    + '<p class="hint">' + esc(info.note || '') + '</p>'
    + '<p class="hint" id="mApplyStatus">'+esc(modelApplicationLabel(info))+'</p><p class="hint" id="mCatalogStatus">'+esc(modelCatalogLabel(info))+'</p><button type="button" id="mRefreshCatalog"'+(busy?' disabled':'')+'>刷新模型索引</button>'
    + (supported ? '<label>模型<select id="mModelChoice"' + (busy ? ' disabled' : '') + '>'
      + selectOptions
      + '<option value="__custom__"' + (custom ? ' selected' : '') + '>自定义模型 ID…</option></select></label>'
      + '<label id="mCustomModel"' + (custom ? '' : ' hidden') + '>模型 ID<input class="mi" id="mModel" placeholder="填写此 Agent 支持的模型 ID" value="' + esc(active)
      + '"' + (busy ? ' disabled' : '') + '></label>' : '')
    + (info.effort_supported !== false && (info.effort_supported || (info.efforts || []).length)
      ? '<label>思考强度<select id="mEffort"' + (busy ? ' disabled' : '') + '></select></label><p class="hint" id="mEffortHint"></p>'
      : '<p class="hint">当前接入未提供 effort 设置接口。</p>')
    + (supported || info.effort_supported ? '<div class="btns"><button type="button" class="pri" id="mSave" disabled>保存设置</button><button type="button" id="mReset"' + (busy ? ' disabled' : '') + '>重置为接入配置</button></div>' : '')
    + '<p class="hint" id="mHint" role="status" aria-live="polite">' + (busy ? '此 AI 正在回复或排队，结束后会自动解锁。' : '保存后从下一条消息生效。') + '</p></section>';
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
        hint('AI 已空闲，现在可以直接修改并保存。');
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
      effort.innerHTML = '<option value="">不支持思考强度</option>';
      effort.value = '';
      effort.disabled = true;
      document.getElementById('mEffortHint').textContent = '此模型未提供可选择的思考强度。';
      if (value) hint('原来的思考强度不适用于此模型，已关闭；请保存设置。');
      return;
    }
    const fallback = (info.default_effort && choices.includes(info.default_effort))
      ? info.default_effort
      : (choices.includes('medium') ? 'medium' : choices[0]);
    const picked = choices.includes(value) ? value : fallback;
    effort.innerHTML = choices.map(item => '<option value="' + esc(item) + '"' + (item === picked ? ' selected' : '') + '>' + esc((EFFORT_LABELS[item] || item) + ' · ' + item) + '</option>').join('');
    effort.value = picked;
    effort.disabled = isBusy || saving;
    document.getElementById('mEffortHint').textContent = '选项随模型变化；更高的思考强度通常需要更长时间。';
    if (value && !choices.includes(value)) hint('原来的思考强度不适用于此模型，已切换为 ' + (EFFORT_LABELS[picked] || picked) + '；请保存设置。');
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
    hint('已切回当前接入配置，保存后生效。');
    update();
  };
  save.onclick = async () => {
    if (isBusy || saving || !dirty()) return;
    const selectedModel = resetRequested ? '' : (model ? model.value.trim() : '');
    const selectedEffort = resetRequested ? '' : (effort ? effort.value : '');
    saving = true; update(); reset.disabled = true; if (choice) choice.disabled = true; if (model) model.disabled = true; if (effort) effort.disabled = true;
    hint('正在保存…');
    try {
      const [ok, data] = await post(url, {ai, model:selectedModel, effort:selectedEffort});
      if (!ok) throw Error(data.error || '保存失败，请重试');
      info.model = selectedModel; info.effort = selectedEffort;
      if(data.model)Object.assign(info,data.model);
      resetRequested = false;
      initModel = activeModelId(info);
      initEffort = activeEffortId(info, initModel);
      const application=document.getElementById('mApplyStatus');if(application && current())application.textContent=modelApplicationLabel(info);
      hint('已保存，下一条消息使用新设置。');
      if (current()) {
        try { await loadState(); }
        catch (error) { hint('设置已保存，暂时无法刷新会话状态。'); }
        if (current()) {
          const latest = S && S.ais && S.ais[ai] && S.ais[ai].model;
          if (latest) document.getElementById('mCurrent').textContent = '当前设置：' + roomModelSummary(latest) + ' · 仅此会话';
        }
      }
    } catch (error) { hint(error.message || '保存失败，请检查连接后重试。'); }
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
    if (catalogEl) catalogEl.textContent = '正在获取模型索引…';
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
      if(!ok)throw Error(result.error || '刷新失败');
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
        choice.innerHTML=(models.length?models.map(value=>'<option value="'+esc(value)+'">'+esc(modelOptionLabel(info, value))+'</option>').join(''):'<option value="" disabled>未获取到模型索引（请点上方刷新）</option>')+'<option value="__custom__">自定义模型 ID…</option>';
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
    EFFORT_LABELS, modelOptionLabel, modelEfforts, modelSettingsMarkup, bindModelSettings
  });
}
