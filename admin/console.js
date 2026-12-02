const byId = id => document.getElementById(id);
let token = '', accounts = [], ownId, selected;
let samples = [];
let series = {ram:[], temperature:[], speed:[]};
function showPage(hash = location.hash) {
  const links = [...byId('navigation').querySelectorAll('a')];
  const active = links.find(link => link.hash === hash) || links[0];
  for (const link of links) {
    byId(link.hash.slice(1)).hidden = link !== active;
    if (link === active) link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  byId(active.hash.slice(1)).querySelector('h1').focus({preventScroll:true});
}
window.addEventListener('hashchange', () => { if (!byId('overview').hidden) showPage(); });
function drawPerformance() {
  const selector = byId('performance-series');
  const rows = series[selector.value].filter(row => Number.isFinite(row.value));
  const last = rows.at(-1);
  byId('performance-value').textContent = last ? `${selector.selectedOptions[0].text}: ${last.value} · ${new Date(last.time*1000).toLocaleTimeString()} · точек: ${rows.length}` : 'Нет измерений';
  const start = rows[0]?.time ?? 0, duration = Math.max(0.001, (last?.time ?? 0) - start);
  const maximum = Math.max(1, ...rows.map(row => row.value));
  byId('performance-curve').setAttribute('points', rows.map(row => `${600*(row.time-start)/duration},${89-88*row.value/maximum}`).join(' '));
}
byId('performance-series').onchange = drawPerformance;
const gib = bytes => (bytes / 2 ** 30).toFixed(1);
function drawTelemetry(data) {
  samples = data;
  const last = samples.at(-1);
  byId('system').textContent = last ? `CPU ${last.cpu}% · RAM ${last.ram}% (${gib(last.ram_available)} ГиБ доступно) · диск ${gib(last.disk_free)} / ${gib(last.disk_total)} ГиБ свободно` : 'Нет измерения';
  const slider = byId('sample'); slider.max = Math.max(0, samples.length - 1); slider.value = slider.max;
  const start = samples[0]?.time ?? 0, span = Math.max(1,(last?.time ?? 0)-start);
  byId('curve').setAttribute('points',samples.map(s => `${(s.time-start)*600/span},${89-s.cpu*.88}`).join(' '));
  slider.oninput = () => { const s = samples[Number(slider.value)]; byId('point').textContent = s ? `${new Date(s.time*1000).toLocaleTimeString()} · CPU ${s.cpu}%` : ''; };
  slider.oninput();
  for (const key of ['cpu','ram']) {
    const value = last?.[key], meter = byId(`${key}-meter`);
    meter.hidden = !Number.isFinite(value);
    byId(`${key}-reading`).textContent = meter.hidden ? 'Нет измерения' : `${value}%`;
    if (!meter.hidden) meter.value = value;
  }
  byId('overview-curve').setAttribute('points',byId('curve').getAttribute('points'));
  const chart = byId('overview-curve').ownerSVGElement;
  chart.classList.toggle('no-history',samples.length < 2);
}
const notice = text => { byId('notice').textContent = text; };

async function api(path, method = 'GET', data) {
  const headers = { 'Content-Type': 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, { method, headers, body: JSON.stringify(data), cache: 'no-store', redirect: 'error' });
  if (!response.ok) throw Error(({401:'Вход отклонён или истекла сессия.',403:'Требуются права администратора.',429:'Слишком много запросов. Попробуйте позже.'})[response.status] || `Запрос не выполнен: HTTP ${response.status}`);
  return response.json();
}
function render() {
  const keys = byId('key-accounts'); keys.replaceChildren();
  for (const user of accounts) {
    const item = document.createElement('li'), access = document.createElement('button');
    access.textContent = user.name; access.onclick = () => openAccess(user); item.append(access); keys.append(item);
  }
  const list = byId('users'); list.replaceChildren();
  for (const user of accounts.filter(u => u.name.toLowerCase().includes(byId('filter').value.toLowerCase()))) {
    const row = document.createElement('tr');
    const title = document.createElement('strong'); title.textContent = user.name;
    const state = document.createElement('span'); state.textContent = user.blocked ? 'Заблокирован' : user.admin ? 'Администратор' : 'Пользователь';
    const button = document.createElement('button'); button.disabled = user.id === ownId;
    button.textContent = user.blocked ? 'Разблокировать' : 'Заблокировать';
    button.onclick = () => { selected = user; byId('question').textContent = `${button.textContent} ${user.name}? ${user.blocked ? 'Потребуется новый вход.' : 'Все ключи и сессии будут отозваны.'}`; byId('confirm').showModal(); };
    const access = document.createElement('button'); access.textContent='Доступ'; access.onclick=()=>openAccess(user);
    const actions = document.createElement('details'), toggle = document.createElement('summary');
    toggle.textContent = 'Действия'; toggle.setAttribute('aria-label','Действия: '+user.name);
    actions.append(toggle,button);
    for (const content of [title,state,access,actions]) row.insertCell().append(content);
    list.append(row);
  }
  if (!list.children.length) {
    const empty = list.insertRow().insertCell(); empty.colSpan = 4; empty.textContent = 'Пользователи не найдены.';
  }
}
async function refresh() {
  notice('Загрузка…');
  byId('overview').setAttribute('aria-busy','true');
  try {
    const [users, status, hardware, system, failures, model, counts] = await Promise.all([api('/api/admin/users'), api('/api/status'), api('/api/admin/gpu'), api('/api/admin/system'), api('/api/admin/errors'), api('/api/admin/model'), api('/api/admin/requests')]);
    byId('request-counts').textContent = `С запуска API · запросов: ${counts.total} · с ошибкой: ${counts.failed} · из них обрывов SSE: ${counts.stream_errors} · аккаунтов: ${users.length}`;
    const states = {mock:'тестовый движок', loaded:'загружена', sleeping:'выгружена до следующего запроса', unknown:'нет измерения'};
    byId('residency').textContent = `${model.model} · ${states[model.residency] || states.unknown}`;
    const admission = byId('model-admission'); admission.disabled = false;
    admission.textContent = model.accepting ? 'Приостановить новые генерации' : 'Возобновить генерации';
    admission.onclick = async () => {
      if (!window.confirm(`${admission.textContent} для ${model.model}? Уже принятые запросы продолжат работу.`)) return;
      admission.disabled = true;
      try { await api('/api/admin/model/admission','PUT',{model:model.model, accepting:!model.accepting}); await refresh(); }
      catch (error) { notice(error.message); }
    };
    const list = byId('errors');
    list.replaceChildren();
    for (const entry of failures.errors) {
      const item = document.createElement('li');
      const failure = entry.kind === 'sse' ? `Обрыв генерации SSE (HTTP ${entry.status})` : `HTTP ${entry.status}`;
      item.textContent = `${new Date(entry.time*1000).toLocaleTimeString()} · ${failure} · ${entry.route} · ${entry.elapsed_ms} мс`;
      list.append(item);
    }
    if (!list.children.length) list.textContent = 'Ошибок не зарегистрировано.';
    drawTelemetry(system.samples);
    series = {ram:system.samples.map(s => ({time:s.time,value:s.ram})), speed:counts.generation_speeds,
      temperature:hardware.history.map(s => ({time:s.time,value:s.gpus[0]?.temperature_c}))};
    drawPerformance();
    byId('gpu').textContent = hardware.available ? hardware.gpus.map(g =>
      `${g.name} · ${g.temperature_c ?? '—'} °C · загрузка ${g.utilization_pct ?? '—'} % · VRAM ${g.memory_used_mib ?? '—'} / ${g.memory_total_mib ?? '—'} МиБ`).join(' | ') : 'Телеметрия NVIDIA недоступна';
    accounts = users; render();
    byId('queue-state').textContent = `В работе: ${status.active} · Ожидают: ${status.queued}`;
    for (const [id, value] of Object.entries({mode:status.inference, active:status.active, queued:status.queued})) byId(id).textContent = value;
    notice('Данные обновлены');
  } catch (error) {
    accounts = []; render();
    byId('queue-state').textContent = 'Нет измерения';
    byId('request-counts').textContent = 'Нет данных о запросах';
    byId('errors').replaceChildren();
    byId('residency').textContent = 'Состояние модели неизвестно';
    byId('model-admission').disabled = true;
    drawTelemetry([]);
    series = {ram:[],temperature:[],speed:[]}; drawPerformance();
    byId('gpu').textContent = 'Нет измерения';
    for (const id of ['mode','active','queued']) byId(id).textContent = '—';
    notice(error.message); throw error;
  } finally { byId('overview').setAttribute('aria-busy','false'); }
}
byId('login').onsubmit = async event => {
  event.preventDefault(); const form = event.currentTarget; const data = Object.fromEntries(new FormData(form));
  form.elements.password.value = ''; const button = form.querySelector('button'); button.disabled = true;
  try {
    token = (await api('/api/auth/login','POST',{...data, device:'Веб-консоль'})).access_token;
    ownId = (await api('/api/users/me')).id;
    await refresh(); form.hidden = true; byId('overview').hidden = false; showPage();
  } catch (error) {
    if (token) await api('/api/auth/logout','POST').catch(() => {});
    token = ''; notice(error.message);
  } finally { button.disabled = false; }
};
byId('filter').oninput = render;
byId('refresh').onclick = () => refresh().catch(() => {});
const accountDialog = byId('account-dialog'), accountForm = byId('account-form');
byId('new-account').onclick = () => { byId('account-result').textContent = ''; accountDialog.showModal(); };
byId('cancel-account').onclick = () => accountDialog.close();
accountDialog.onclose = () => accountForm.reset();
accountForm.onsubmit = async event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(accountForm));
  accountForm.elements.password.value = '';
  const submit = accountForm.querySelector('[type=submit]'); submit.disabled = true;
  try {
    await api('/api/admin/users', 'POST', data);
    accountDialog.close(); await refresh(); notice('Пользователь создан');
  } catch (error) { byId('account-result').textContent = error.message; }
  finally { submit.disabled = false; }
};
const sections = [ ['Обновить обзор','refresh'], ['Поиск пользователей','filter'], ['Ошибки HTTP','errors'],
  ['Резервная копия','backup'], ['Процессор, память и диск','telemetry'] ];
function renderCommands() {
  const list = byId('command-list'); list.replaceChildren();
  const query = byId('command-search').value.trim().toLowerCase();
  for (const [label, id] of sections.filter(([label]) => label.toLowerCase().includes(query))) {
    const button = document.createElement('button'); button.textContent = label;
    button.onclick = () => {
      byId('commands').close();
      const target = byId(id), details = target.closest('details');
      const page = target.closest('.page');
      if (page) { history.pushState(null,'','#'+page.id); showPage(); }
      if (details) { details.open = true; details.querySelector('summary').focus(); }
      else { target.focus(); if (id === 'refresh') target.click(); }
    };
    const item = document.createElement('li'); item.append(button); list.append(item);
  }
  if (!list.children.length) list.textContent = 'Команд не найдено';
}
byId('open-commands').onclick = () => {
  byId('command-search').value = ''; renderCommands(); byId('commands').showModal(); byId('command-search').focus();
};
byId('command-search').oninput = renderCommands;
byId('command-search').onkeydown = event => {
  if (event.key === 'Enter') { event.preventDefault(); byId('command-list').querySelector('button')?.click(); }
};
byId('close-commands').onclick = () => byId('commands').close();
document.addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && !byId('overview').hidden && !document.querySelector('dialog[open]')) {
    event.preventDefault(); byId('open-commands').click();
  }
});
async function refreshBackup() {
  const output = byId('backup-status');
  output.textContent = 'Загрузка…';
  try {
    const {latest} = await api('/api/admin/backup');
    output.textContent = latest ? `${latest.backend} · ${new Date(latest.completed_at*1000).toLocaleString()} · ${latest.size} байт` : 'Завершённые копии не зарегистрированы';
  } catch (error) { output.textContent = error.message; }
}
byId('backup').ontoggle = () => { if (byId('backup').open) refreshBackup(); };
byId('cancel').onclick = () => byId('confirm').close();
byId('apply').onclick = async () => {
  byId('confirm').close();
  try { await api(`/api/admin/users/${selected.id}`, 'PATCH', {blocked:!selected.blocked}); await refresh(); }
  catch (error) { notice(error.message); }
};
byId('invite').onclick = async () => {
  const output = byId('code'); output.hidden = true;
  try { output.textContent = (await api('/api/admin/invites','POST')).invite; output.hidden = false; notice('Передайте одноразовое приглашение приватно.'); }
  catch (error) { notice(error.message); }
};
byId('logout').onclick = async () => {
  try { await api('/api/auth/logout','POST'); location.reload(); }
  catch (error) { notice(error.message); }
};
function displayPreference(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(`privateai.${key}`);
    localStorage.setItem(`privateai.${key}`, value);
  } catch { /* The console also works when browser storage is unavailable. */ }
}
const root = document.documentElement;
root.classList.toggle('light', displayPreference('theme') === 'light');
byId('theme').onclick = () => displayPreference('theme', root.classList.toggle('light') ? 'light' : 'dark');
const motion = byId('motion');
motion.value = displayPreference('motion') || 'system';
root.dataset.motion = motion.value || 'system';
motion.onchange = () => { root.dataset.motion = motion.value; displayPreference('motion', motion.value); };

async function openAccess(user) {
  selected = user; const dialog=byId('access'); const list=byId('credentials');
  byId('access-title').textContent='Доступ: '+user.name; byId('limit').value=user.queue_limit;
  byId('erase-user').hidden = !user.blocked || ownId === user.id;
  byId('change-role').hidden = !!user.blocked || ownId === user.id;
  byId('change-role').textContent = user.admin ? 'Снять роль администратора' : 'Назначить администратором';
  byId('access-note').textContent='Загрузка…'; list.replaceChildren(); if (!dialog.open) dialog.showModal();
  try {
    const rows=await api(`/api/admin/users/${user.id}/access`);
    if (!dialog.open || selected.id!==user.id) return;
    for (const cred of rows) {
      const row=document.createElement('li'), title=document.createElement('span'), revoke=document.createElement('button');
      title.textContent=`${cred.kind==='key'?'Ключ':'Сессия'} · ${cred.label} · до ${new Date(cred.expires*1000).toLocaleDateString()}`;
      revoke.textContent='Отозвать'; revoke.onclick=async()=>{
        if (!window.confirm(`Отозвать ${cred.label} у ${user.name}?`)) return;
        try { await api(`/api/admin/users/${user.id}/access/${cred.kind}/${cred.id}`,'DELETE'); row.remove(); byId('access-note').textContent='Отозвано'; }
        catch(error){byId('access-note').textContent=error.message;}
      }; row.append(title,revoke); list.append(row);
    }
    byId('access-note').textContent=rows.length?'':'Нет действующих сессий или ключей';
  } catch(error){byId('access-note').textContent=error.message;}
}
byId('close-access').onclick=()=>byId('access').close();
byId('change-role').onclick = async () => {
  const user = selected;
  const name = window.prompt(`${byId('change-role').textContent}? Сессии и ключи будут отозваны. Введите имя: ${user.name}`);
  if (name !== user.name) return;
  try {
    await api(`/api/admin/users/${user.id}/role`,'PUT',{role:user.admin?'user':'admin',confirm_name:name});
    byId('access').close(); await refresh(); notice('Роль изменена · нужен новый вход');
  } catch (error) { byId('access-note').textContent=error.message; }
};
byId('erase-user').onclick = async () => {
  const user = selected;
  const name = window.prompt(`Все диалоги аккаунта будут удалены из действующей базы. Введите имя: ${user.name}`);
  if (name !== user.name) return;
  try {
    await api(`/api/admin/users/${user.id}`, 'DELETE', {confirm_name:name});
    byId('access').close(); await refresh(); notice('Аккаунт удалён');
  } catch (error) { byId('access-note').textContent = error.message; }
};
byId('save-limit').onclick=async()=>{
  const value=byId('limit').valueAsNumber;
  if (!Number.isInteger(value) || value<1 || value>16) {byId('access-note').textContent='Допустимо от 1 до 16'; return;}
  try {await api(`/api/admin/users/${selected.id}/queue-limit`,'PUT',{value}); selected.queue_limit=value; byId('access-note').textContent='Лимит сохранён';}
  catch(error){byId('access-note').textContent=error.message;}
};
