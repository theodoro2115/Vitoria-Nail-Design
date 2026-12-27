'use strict';
const WEEK = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo'];
const STATUS = { pendente: 'Pendente', aguardando: 'Aguardando confirmação', confirmado: 'Confirmado', cancelado: 'Cancelado', concluido: 'Concluído' };
const TABS = { agenda: 'Agenda', pedidos: 'Solicitações', clientes: 'Clientes', servicos: 'Serviços', catalogo: 'Catálogo', horarios: 'Horários', config: 'Configurações' };
const state = { tab: 'agenda', mode: 'dia', day: null, today: null, search: '', status: '', lastNote: null, renderId: 0 };
const modal = $('#modal');

async function call(url, data, method) {
  try { return await api(url, data, method); }
  catch (e) { if (e.status === 401) showLogin(); throw e; }
}

function showLogin() { $('#app').hidden = true; $('#login').hidden = false; if (modal.open) modal.close(); }

async function start() {
  const s = await api('/api/admin/session');
  csrf = s.csrf;
  state.today = s.today; state.day = state.day || s.today;
  $('#wa-warning').hidden = s.whatsapp_configured;
  $('#login').hidden = true; $('#app').hidden = false;
  drawTabs(); render(); poll();
}

$('#login-form').addEventListener('submit', e => {
  e.preventDefault();
  busy(e.submitter, async () => {
    await api('/api/admin/login', { password: $('#password').value });
    $('#password').value = '';
    await start();
  });
});
$('#logout').addEventListener('click', () => busy(null, async () => { await call('/api/admin/logout', {}); showLogin(); }));

function drawTabs() {
  $('#tabs').replaceChildren(...Object.entries(TABS).map(([key, label]) => h('button', {
    type: 'button', class: state.tab === key ? 'on' : '', 'data-tab': key,
    onclick: () => { state.tab = key; drawTabs(); render(); } }, label)));
}

/* ---------- notificações ---------- */
async function poll() {
  clearTimeout(poll.timer);
  if ($('#app').hidden) return;
  try {
    const r = await call('/api/admin/notifications');
    const newest = r.items[0]?.id || 0;
    if (state.lastNote !== null && newest > state.lastNote) {
      toast(r.items[0].title + ': ' + r.items[0].body);
      if (window.Notification?.permission === 'granted') new Notification(r.items[0].title, { body: r.items[0].body });
      if (['agenda', 'pedidos'].includes(state.tab) && !modal.open) render();
    }
    state.lastNote = newest;
    $('#unread').textContent = r.unread > 99 ? '99+' : r.unread;
    $('#unread').hidden = !r.unread;
    drawNotes(r.items);
  } catch { /* tenta novamente no próximo ciclo */ }
  poll.timer = setTimeout(poll, 15000);
}

function drawNotes(items) {
  $('#notifications').replaceChildren(
    h('div', { class: 'note-head' }, h('b', {}, 'Notificações'),
      h('button', { type: 'button', class: 'link', onclick: () => busy(null, async () => { await call('/api/admin/notifications/read', {}); poll(); }) }, 'Marcar como lidas')),
    window.Notification?.permission === 'default' ? h('button', { type: 'button', class: 'link', onclick: () => Notification.requestPermission().then(poll) }, 'Ativar avisos deste navegador') : '',
    ...items.map(n => h('button', { type: 'button', class: 'note' + (n.seen ? '' : ' new'), onclick: () => busy(null, async () => {
      await call('/api/admin/notifications/read', { id: n.id });
      $('#notifications').hidden = true;
      if (n.appointment_id) openAppointment(n.appointment_id);
      poll();
    }) }, h('b', {}, n.title), h('span', {}, n.body), h('small', {}, new Date(n.created_at).toLocaleString('pt-BR')))),
    items.length ? '' : h('p', { class: 'hint' }, 'Nada por aqui ainda.'));
}
$('#bell').addEventListener('click', () => {
  const box = $('#notifications');
  box.hidden = !box.hidden;
  $('#bell').setAttribute('aria-expanded', String(!box.hidden));
});

/* ---------- utilidades de tela ---------- */
const button = (label, fn, cls = 'small') => h('button', { type: 'button', class: 'btn ' + cls, onclick: e => busy(e.currentTarget, fn) }, label);

function apptRow(a, withDate) {
  return h('button', { type: 'button', class: 'item ' + a.status, onclick: () => busy(null, () => openAppointment(a.id)) },
    h('time', {}, withDate ? h('small', {}, brDate(a.date)) : '', h('b', {}, a.time), h('small', {}, 'até ' + a.end)),
    h('span', { class: 'who' }, h('b', {}, a.name), h('small', {}, a.service_name),
      h('small', { class: a.location === 'domicilio' ? 'home' : '' }, icon(a.location === 'domicilio' ? 'house' : 'store'),
        a.location === 'domicilio' ? ` Domicílio · ${a.district}` : ' Estabelecimento')),
    h('span', { class: 'tags' }, h('span', { class: 'badge ' + a.status }, a.status_label),
      a.req_type ? h('span', { class: 'badge pendente' }, 'Pede ' + a.req_type) : '',
      a.code_expired && a.status === 'aguardando' ? h('span', { class: 'badge cancelado' }, 'Código expirado') : ''));
}

const list = (rows, withDate, empty = 'Nenhum agendamento.') =>
  h('div', { class: 'list' }, rows.length ? rows.map(a => apptRow(a, withDate)) : h('p', { class: 'hint' }, empty));

/* ---------- abas ---------- */
const views = {
  async agenda(view) {
    const d = toDate(state.day);
    let from = new Date(d), to = new Date(d);
    if (state.mode === 'semana') { from.setDate(d.getDate() - (d.getDay() + 6) % 7); to = new Date(from); to.setDate(from.getDate() + 6); }
    if (state.mode === 'mês') { from = new Date(d.getFullYear(), d.getMonth(), 1, 12); to = new Date(d.getFullYear(), d.getMonth() + 1, 0, 12); }
    let query = `from=${isoDate(from)}&to=${isoDate(to)}`;
    if (state.status) query = `status=${state.status}&` + query;
    const rows = await call('/api/admin/appointments?' + query);
    const move = step => {
      const n = new Date(d);
      if (state.mode === 'mês') n.setMonth(n.getMonth() + step, 1); else n.setDate(n.getDate() + step * (state.mode === 'semana' ? 7 : 1));
      state.day = isoDate(n); render();
    };
    const title = state.mode === 'dia' ? d.toLocaleDateString('pt-BR', { weekday: 'long', day: 'numeric', month: 'long' })
      : state.mode === 'semana' ? `${brDate(isoDate(from))} a ${brDate(isoDate(to))}` : d.toLocaleDateString('pt-BR', { month: 'long', year: 'numeric' });
    view.append(h('div', { class: 'toolbar' },
      h('div', { class: 'seg' }, ['dia', 'semana', 'mês'].map(m => h('button', { type: 'button', class: state.mode === m ? 'on' : '', 'data-mode': m, onclick: () => { state.mode = m; render(); } }, m))),
      h('input', { type: 'date', value: state.day, 'aria-label': 'Data', onchange: e => { if (e.target.value) { state.day = e.target.value; render(); } } }),
      h('select', { 'aria-label': 'Status', onchange: e => { state.status = e.target.value; render(); } },
        h('option', { value: '' }, 'Todos os status'), Object.entries(STATUS).map(([k, v]) => h('option', { value: k, selected: state.status === k }, v)))),
      h('div', { class: 'period' }, h('button', { type: 'button', class: 'cal-nav', 'aria-label': 'Anterior', onclick: () => move(-1) }, icon('chevron-left')),
        h('h2', {}, title), h('button', { type: 'button', class: 'cal-nav', 'aria-label': 'Próximo', onclick: () => move(1) }, icon('chevron-right'))),
      h('p', { class: 'legend' }, Object.entries(STATUS).map(([k, v]) => h('span', { class: k }, v))));
    if (state.mode === 'dia') return view.append(list(rows, false, 'Dia livre: nenhum agendamento.'));
    const days = [];
    for (let x = new Date(from); x <= to; x.setDate(x.getDate() + 1)) days.push(isoDate(x));
    const grid = h('div', { class: state.mode === 'semana' ? 'week' : 'month' });
    if (state.mode === 'mês') grid.append(...['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'].map(x => h('b', {}, x)),
      ...Array.from({ length: (from.getDay() + 6) % 7 }, () => h('span')));
    for (const iso of days) {
      const mine = rows.filter(a => a.date === iso);
      const open = () => { state.day = iso; state.mode = 'dia'; render(); };
      if (state.mode === 'semana') {
        grid.append(h('section', {}, h('button', { type: 'button', class: 'link', onclick: open },
          toDate(iso).toLocaleDateString('pt-BR', { weekday: 'short', day: '2-digit', month: '2-digit' })),
          mine.length ? mine.map(a => apptRow(a)) : h('p', { class: 'hint' }, 'Livre')));
      } else {
        grid.append(h('button', { type: 'button', class: 'cell' + (iso === state.today ? ' today' : ''), onclick: open, 'aria-label': `${brDate(iso)}: ${mine.length} agendamentos` },
          h('b', {}, String(+iso.slice(8))), mine.slice(0, 8).map(a => h('i', { class: a.status, title: `${a.time} ${a.name}` }, h('span', {}, a.time)))));
      }
    }
    view.append(grid);
  },

  async pedidos(view) {
    const rows = await call('/api/admin/appointments?open_requests=1');
    const waiting = await call('/api/admin/appointments?status=aguardando');
    view.append(h('h2', {}, 'Para analisar'), list(rows, true, 'Nenhuma solicitação pendente.'),
      h('h2', {}, 'Aguardando a cliente informar o código'), list(waiting, true, 'Ninguém aguardando.'));
  },

  async clientes(view) {
    const people = await call('/api/admin/clients');
    const box = h('div', { class: 'list' });
    const history = h('div');
    const draw = () => {
      const q = state.search.toLowerCase();
      box.replaceChildren(...people.filter(c => `${c.first_name} ${c.last_name} ${c.phone}`.toLowerCase().includes(q)).map(c => {
        const full = `${c.first_name} ${c.last_name}`;
        return h('article', { class: 'item plain' }, h('span', { class: 'who' }, h('b', {}, full),
          h('small', {}, c.phone || 'Sem WhatsApp ainda'), h('small', {}, `${c.total} agendamento(s), ${c.done || 0} concluído(s)${c.last_date ? ' · último: ' + brDate(c.last_date) : ''}`),
          c.must_change ? h('small', {}, 'Com senha provisória') : ''),
          h('span', { class: 'tags' },
            button('Histórico', async () => {
              history.replaceChildren(h('h2', {}, 'Histórico de ' + full), list(await call('/api/admin/clients/' + c.id), true));
              history.scrollIntoView({ behavior: 'smooth' });
            }, 'small outline'),
            button('Redefinir senha', async () => {
              if (!confirm(`Gerar senha provisória para ${full}? Confira antes, pelo WhatsApp, que o pedido é mesmo dela.`)) return;
              const r = await call(`/api/admin/clients/${c.id}/password`, {});
              const msg = `Olá, ${c.first_name}! Sua senha provisória no site é: ${r.password}\nEntre com seu nome e sobrenome e crie uma nova senha.`;
              showModal('Senha provisória', h('p', {}, 'Anote ou envie agora: ela não será exibida de novo.'), h('p', { class: 'code' }, r.password),
                c.phone ? h('a', { class: 'btn', target: '_blank', rel: 'noopener', href: `https://wa.me/55${c.phone}?text=${encodeURIComponent(msg)}` }, 'Enviar pelo WhatsApp') : '');
            }, 'small outline')));
      }));
      if (!box.children.length) box.append(h('p', { class: 'hint' }, 'Nenhuma cliente encontrada.'));
    };
    view.append(h('h2', {}, 'Clientes'), h('input', { type: 'search', placeholder: 'Buscar por nome ou telefone', value: state.search, oninput: e => { state.search = e.target.value; draw(); } }), box, history);
    draw();
  },

  async servicos(view) {
    const services = await call('/api/admin/services');
    view.append(h('div', { class: 'title' }, h('h2', {}, 'Serviços'), button('Novo serviço', () => editService())),
      h('div', { class: 'list' }, services.map(s => h('button', { type: 'button', class: 'item plain', onclick: () => editService(s) },
        h('img', { src: imgUrl(s.image_id), alt: '' }),
        h('span', { class: 'who' }, h('b', {}, s.name), h('small', {}, `${money(s.price_cents)} · ${duration(s.duration_min)}`)),
        h('span', { class: 'tags' }, h('span', { class: 'badge ' + (s.active ? 'confirmado' : 'cancelado') }, s.active ? 'No site' : 'Oculto'))))));
  },

  async catalogo(view) {
    const items = await call('/api/admin/gallery');
    const files = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp', multiple: true, required: true, id: 'gallery-files' });
    const title = h('input', { maxLength: 80 }), category = h('input', { maxLength: 40 }), home = h('input', { type: 'checkbox' });
    const send = h('button', { class: 'btn', type: 'submit' }, 'Adicionar ao catálogo');
    view.append(h('h2', {}, 'Catálogo de imagens'),
      h('form', { class: 'box', onsubmit: e => {
        e.preventDefault();
        busy(send, async () => {
          for (const file of files.files) {
            const id = await upload(file);
            await call('/api/admin/gallery', { image_id: id, title: title.value, category: category.value, home: home.checked, sort: 0 });
          }
          toast('Imagens adicionadas.'); render();
        });
      } }, field('Fotos (até 8 MB cada)', files), h('div', { class: 'row' }, field('Título', title), field('Categoria', category)),
        h('label', { class: 'check' }, home, h('span', {}, 'Mostrar no catálogo de atendimento em domicílio')), send),
      h('div', { class: 'thumbs' }, items.map(g => h('figure', {}, h('img', { src: imgUrl(g.image_id), alt: g.title }),
        h('figcaption', {}, g.title || 'Sem título', g.home ? h('small', {}, 'Domicílio') : ''),
        button('Remover', async () => { if (confirm('Remover esta imagem do catálogo?')) { await call('/api/admin/gallery/' + g.id, {}, 'DELETE'); render(); } }, 'small outline')))));
  },

  async horarios(view) {
    const s = await call('/api/admin/schedule');
    const timeInput = v => h('input', { type: 'time', required: true, value: v });
    const remove = (kind, id) => button('Remover', async () => { await call(`/api/admin/schedule/${kind}/${id}`, {}, 'DELETE'); render(); }, 'small outline');
    const rows = (items, kind, label) => h('ul', { class: 'rows' }, items.map(r => h('li', {}, h('span', {}, label(r)), remove(kind, r.id))),
      items.length ? '' : h('li', { class: 'hint' }, 'Nada cadastrado.'));
    const form = (kind, fields, read, label) => {
      const send = h('button', { class: 'btn small', type: 'submit' }, label);
      return h('form', { onsubmit: e => {
        e.preventDefault();
        busy(send, async () => {
          const r = await call('/api/admin/schedule/' + kind, read());
          if (r.clashes?.length) alert('Bloqueio salvo. Atenção: já existem horários marcados nesse período:\n' + r.clashes.join('\n'));
          toast('Salvo.'); render();
        });
      } }, h('div', { class: 'row' }, fields), send);
    };
    const wd = h('select', {}, WEEK.map((d, i) => h('option', { value: i }, d))), ws = timeInput('09:00'), we = timeInput('12:00');
    const dd = h('input', { type: 'date', required: true, min: state.today }), ds = timeInput('09:00'), de = timeInput('18:00');
    const b1 = h('input', { type: 'date', required: true, min: state.today, id: 'block-date' }), b2 = h('input', { type: 'date', min: state.today });
    const bs = timeInput('00:00'), be = timeInput('23:59'), why = h('input', { maxLength: 100 });
    view.append(
      h('section', { class: 'box' }, h('h2', {}, 'Horários da semana'),
        rows(s.hours, 'hours', r => `${WEEK[r.weekday]}: ${hhmm(r.start_min)} às ${hhmm(r.end_min)}`),
        form('hours', [field('Dia', wd), field('Das', ws), field('Até', we)], () => ({ weekday: wd.value, start: ws.value, end: we.value }), 'Adicionar período')),
      h('section', { class: 'box' }, h('h2', {}, 'Datas especiais'),
        h('p', { class: 'hint' }, 'Os períodos daqui substituem os da semana somente naquela data.'),
        rows(s.day_hours, 'day_hours', r => `${brDate(r.date)}: ${hhmm(r.start_min)} às ${hhmm(r.end_min)}`),
        form('day_hours', [field('Data', dd), field('Das', ds), field('Até', de)], () => ({ date: dd.value, start: ds.value, end: de.value }), 'Adicionar data')),
      h('section', { class: 'box' }, h('h2', {}, 'Bloquear datas e horários'),
        rows(s.blocks, 'blocks', r => `${brDate(r.date)}: ${hhmm(r.start_min)} às ${hhmm(r.end_min)}${r.reason ? ' · ' + r.reason : ''}`),
        form('blocks', [field('Data inicial', b1), field('Data final (opcional)', b2), field('Das', bs), field('Até', be), field('Motivo', why)],
          () => ({ date: b1.value, date_end: b2.value, start: bs.value, end: be.value, reason: why.value }), 'Bloquear')));
  },

  async config(view) {
    const cfg = await call('/api/admin/settings');
    const inputs = {};
    const input = (key, label, type = 'text') => {
      let el;
      if (type === 'area') el = h('textarea', { rows: 4, maxLength: 3000, value: cfg[key] });
      else if (type === 'bool') el = h('select', {}, h('option', { value: '1' }, 'Disponível'), h('option', { value: '0' }, 'Desativado'));
      else el = h('input', { type, value: cfg[key], min: type === 'number' ? 0 : null });
      if (type === 'bool') el.value = cfg[key];
      inputs[key] = el;
      return field(label, el);
    };
    const money_ = h('input', { type: 'number', min: 0, step: '0.01', value: (cfg.home_fee_cents / 100).toFixed(2) });
    const send = h('button', { class: 'btn', type: 'submit' }, 'Salvar configurações');
    view.append(h('form', { onsubmit: e => {
      e.preventDefault();
      busy(send, async () => {
        const data = Object.fromEntries(Object.entries(inputs).map(([k, el]) => [k, el.value]));
        data.home_fee_cents = Math.round(+money_.value * 100);
        await call('/api/admin/settings', data); toast('Configurações salvas.');
      });
    } },
      h('section', { class: 'box' }, h('h2', {}, 'Contatos e redes'),
        input('whatsapp', 'WhatsApp (com DDD)'), input('instagram', 'Link do Instagram', 'url'), input('pinterest', 'Link do Pinterest', 'url')),
      h('section', { class: 'box' }, h('h2', {}, 'Locais de atendimento'),
        h('div', { class: 'row' }, input('studio_enabled', 'No estabelecimento', 'bool'), input('home_enabled', 'Em domicílio', 'bool')),
        input('studio_address', 'Endereço do estabelecimento', 'area'), input('studio_info', 'Como chegar / informações', 'area'),
        input('studio_maps', 'Link do mapa (https://...)', 'url'), input('home_info', 'Informações do atendimento em domicílio', 'area'),
        field('Taxa de deslocamento (R$)', money_)),
      h('section', { class: 'box' }, h('h2', {}, 'Regras da agenda'),
        h('div', { class: 'row' }, input('slot_step', 'Intervalo entre horários (min)', 'number'), input('lead_min', 'Antecedência mínima (min)', 'number'),
          input('max_days', 'Agenda aberta por (dias)', 'number'), input('travel_min', 'Deslocamento antes e depois (min)', 'number'),
          input('cleanup_min', 'Folga entre clientes (min)', 'number'), input('code_hours', 'Validade do código (horas)', 'number'))),
      h('section', { class: 'box' }, h('h2', {}, 'Textos do site'),
        input('about', 'Sobre', 'area'), input('guide_extension', 'O que é o alongamento', 'area'), input('guide_techniques', 'Técnicas utilizadas', 'area'),
        input('guide_maintenance', 'Manutenção', 'area'), input('guide_care', 'Cuidados', 'area')), send));
  }
};

async function render() {
  const id = ++state.renderId;
  const holder = h('div');
  await busy(null, () => views[state.tab](holder));
  if (id === state.renderId) $('#view').replaceChildren(holder);  // descarta telas antigas
}

async function upload(file) {
  const data = new FormData();
  data.append('file', file);
  return (await call('/api/admin/images', data)).id;
}

/* ---------- janelas ---------- */
function showModal(title, ...content) {
  modal.replaceChildren(h('button', { type: 'button', class: 'close', 'aria-label': 'Fechar', onclick: () => modal.close() }, icon('xmark')),
    h('h2', {}, title), ...content.filter(Boolean));
  if (!modal.open) modal.showModal();
}

function editService(s) {
  s = s || { name: '', category: '', short: '', details: '', price_cents: null, duration_min: 60, image_id: null, active: 1, home_ok: 1, sort: 100 };
  const name = h('input', { required: true, value: s.name, maxLength: 80 }), category = h('input', { value: s.category, maxLength: 40 });
  const short = h('input', { value: s.short, maxLength: 200 }), details = h('textarea', { rows: 4, value: s.details, maxLength: 2000 });
  const price = h('input', { type: 'number', min: 0, step: '0.01', value: s.price_cents === null ? '' : (s.price_cents / 100).toFixed(2) });
  const minutes = h('input', { type: 'number', min: 5, max: 720, required: true, value: s.duration_min });
  const order = h('input', { type: 'number', min: 0, max: 9999, value: s.sort });
  const file = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp' });
  const active = h('input', { type: 'checkbox', checked: !!s.active }), home = h('input', { type: 'checkbox', checked: !!s.home_ok });
  const send = h('button', { class: 'btn', type: 'submit' }, 'Salvar serviço');
  showModal(s.id ? 'Editar serviço' : 'Novo serviço', h('form', { onsubmit: e => {
    e.preventDefault();
    busy(send, async () => {
      const image_id = file.files[0] ? await upload(file.files[0]) : s.image_id;
      await call('/api/admin/services', { id: s.id, name: name.value, category: category.value, short: short.value, details: details.value,
        price_cents: price.value === '' ? null : Math.round(+price.value * 100), duration_min: minutes.value, image_id,
        active: active.checked, home_ok: home.checked, sort: order.value });
      modal.close(); toast('Serviço salvo.'); render();
    });
  } }, field('Nome', name), h('div', { class: 'row' }, field('Preço em R$ (vazio = sob consulta)', price), field('Duração (minutos)', minutes)),
    h('div', { class: 'row' }, field('Categoria', category), field('Ordem', order)), field('Resumo', short), field('Descrição completa', details),
    s.image_id ? h('img', { src: imgUrl(s.image_id), alt: '', class: 'preview' }) : null, field('Trocar imagem', file),
    h('label', { class: 'check' }, active, h('span', {}, 'Mostrar no site')),
    h('label', { class: 'check' }, home, h('span', {}, 'Disponível em domicílio')), send));
}

async function openAppointment(id) {
  const a = await call('/api/admin/appointments/' + id);
  const act = async (action, data = {}, message = 'Feito.') => {
    const r = await call(`/api/admin/appointments/${a.id}/${action}`, data);
    toast(message); render(); poll();
    if (r.code) return showCode(a, r);
    await openAppointment(a.id);
  };
  const open = ['pendente', 'aguardando', 'confirmado'].includes(a.status);
  const reason = h('input', { maxLength: 200, placeholder: 'Motivo (enviado à cliente)' });
  const date = h('input', { type: 'date', value: a.date, min: state.today, id: 'new-date' }), time = h('input', { type: 'time', value: a.time, id: 'new-time' });
  const code = h('input', { inputMode: 'numeric', maxLength: 6, placeholder: '000000', id: 'admin-code' });
  const line = (k, v) => v ? [h('dt', {}, k), h('dd', {}, v)] : [];
  showModal(a.name,
    h('p', {}, h('span', { class: 'badge ' + a.status }, a.status_label)),
    h('dl', {}, line('Serviço', `${a.service_name} (${duration(a.duration_min)})`), line('Quando', `${brDate(a.date)}, ${a.time} às ${a.end}`),
      line('Valor', money(a.price_cents) + (a.fee_cents ? ` + ${money(a.fee_cents)} deslocamento` : '')),
      line('WhatsApp', h('a', { href: `https://wa.me/55${a.phone}`, target: '_blank', rel: 'noopener' }, a.phone)),
      line('Atendimento', a.location === 'domicilio' ? 'Em domicílio' : 'No estabelecimento'),
      line('Endereço', a.location === 'domicilio' ? h('a', { target: '_blank', rel: 'noopener', href: 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(`${a.address}, ${a.district}, ${a.city}`) }, `${a.address}, ${a.district}, ${a.city}`) : ''),
      line('Referência', a.reference), line('Observações', a.notes), line('Protocolo', a.protocol), line('Motivo do cancelamento', a.cancel_reason),
      line('Código válido até', a.status === 'aguardando' && a.code_expires ? new Date(a.code_expires).toLocaleString('pt-BR') + (a.code_expired ? ' (expirado)' : '') : '')),
    a.req_type ? h('div', { class: 'notice' }, h('b', {}, `Cliente pede ${a.req_type}`),
      h('p', {}, a.req_date ? `Para ${brDate(a.req_date)} às ${a.req_time}. ` : '', a.req_reason),
      h('div', { class: 'actions' }, button('Aceitar pedido', () => act('resolve-request', { accept: true })), button('Recusar pedido', () => act('resolve-request', { accept: false }), 'small outline'))) : null,
    h('div', { class: 'actions' },
      a.status === 'pendente' ? button('Aprovar e gerar código', () => act('approve', {}, 'Aprovado.')) : null,
      a.status === 'aguardando' ? button('Gerar novo código', () => act('code', {}, 'Novo código gerado.'), 'small outline') : null,
      a.status === 'confirmado' ? button('Marcar como concluído', () => act('complete')) : null),
    a.status === 'aguardando' ? h('div', { class: 'inline' }, field('Validar código informado pela cliente', code), button('Validar', () => act('validate', { code: code.value }, 'Confirmado.'))) : null,
    open ? h('details', {}, h('summary', {}, 'Alterar horário'), h('div', { class: 'row' }, field('Nova data', date), field('Novo horário', time)),
      button('Salvar novo horário', () => act('reschedule', { date: date.value, time: time.value }, 'Horário alterado.'))) : null,
    open ? h('details', {}, h('summary', {}, a.status === 'pendente' ? 'Recusar solicitação' : 'Cancelar agendamento'), reason,
      button(a.status === 'pendente' ? 'Recusar' : 'Cancelar agendamento', () => act(a.status === 'pendente' ? 'reject' : 'cancel', { reason: reason.value }, 'Cancelado.'), 'small danger-btn')) : null,
    h('details', {}, h('summary', {}, `Mensagens de WhatsApp (${a.messages.length})`), h('ul', { class: 'log' }, a.messages.map(m => h('li', {},
      h('b', {}, `${m.recipient} · ${m.status.replace('nao_configurado', 'não enviada (não configurado)')}`), m.error ? h('em', {}, m.error) : '', h('span', { class: 'prose' }, m.preview),
      m.status === 'nao_configurado' && !m.preview.startsWith('Código') ? h('a', { target: '_blank', rel: 'noopener', href: `https://wa.me/${m.phone.length > 11 ? '' : '55'}${m.phone}?text=${encodeURIComponent(m.preview)}` }, 'Enviar manualmente') : '')))),
    h('details', {}, h('summary', {}, 'Histórico'), h('ul', { class: 'log' }, a.history.map(x => h('li', {}, h('b', {}, new Date(x.at).toLocaleString('pt-BR')), h('span', {}, `${x.actor}: ${x.action}`))))));
}

function showCode(a, r) {
  showModal('Código de confirmação', h('p', {}, r.sent ? 'Enviando à cliente pelo WhatsApp. Acompanhe o status em "Mensagens".' : 'WhatsApp automático não configurado: envie agora pelo botão abaixo.'),
    h('p', { class: 'code', id: 'code-value' }, r.code),
    h('p', { class: 'hint' }, 'Este código não será exibido novamente.'),
    h('div', { class: 'actions' }, h('a', { class: 'btn small', target: '_blank', rel: 'noopener', href: `https://wa.me/${r.manual_phone}?text=${encodeURIComponent(r.manual_message)}` }, 'Enviar pelo meu WhatsApp'),
      button('Voltar ao agendamento', () => openAppointment(a.id), 'small outline')));
}

start().catch(e => { if (e.status === 401) showLogin(); else { showLogin(); toast(e.message, 'err'); } });
