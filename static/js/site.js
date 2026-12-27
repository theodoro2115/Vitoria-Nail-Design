'use strict';
let site = null;   // dados públicos
let user = null;   // conta logada

const booking = { step: 0, service: null, location: null, date: null, time: null, month: null, slots: null,
                  phone: '', address: '', district: '', city: '', reference: '', notes: '', consent: false,
                  website: '', done: null };
const STEPS = ['Serviço', 'Seus dados', 'Local', 'Data e hora', 'Revisão'];
const waLink = msg => `https://wa.me/${site.settings.whatsapp}` + (msg ? `?text=${encodeURIComponent(msg)}` : '');

/* ---------- conteúdo ---------- */
function socials() {
  const s = site.settings;
  const links = [['instagram', 'Instagram', s.instagram], ['whatsapp', 'WhatsApp', waLink()], ['pinterest-p', 'Pinterest', s.pinterest]];
  $$('[data-socials]').forEach(box => box.replaceChildren(...links.filter(l => l[2]).map(([i, label, url]) =>
    h('a', { href: url, target: '_blank', rel: 'noopener', 'aria-label': label, title: label }, icon(i)))));
  $$('[data-whatsapp]').forEach(a => a.href = waLink('Olá! Vim pelo site e gostaria de uma informação.'));
}

function chips(box, names, pick) {
  const all = ['Todos', ...names];
  box.replaceChildren(...(names.length > 1 ? all : []).map((n, i) => h('button', {
    type: 'button', class: 'chip' + (i ? '' : ' on'),
    onclick: e => { $$('.chip', box).forEach(c => c.classList.remove('on')); e.currentTarget.classList.add('on'); pick(n === 'Todos' ? null : n); }
  }, n)));
}

function startBooking(service) {
  Object.assign(booking, { service, date: null, time: null, done: null, step: 1 });
  if (!service.home_ok && booking.location === 'domicilio') booking.location = null;
  renderWizard();
  $('#agendar').scrollIntoView();
}

function openDetails(s) {
  const d = $('#details');
  d.replaceChildren(
    h('button', { class: 'close', 'aria-label': 'Fechar', onclick: () => d.close() }, icon('xmark')),
    h('img', { src: imgUrl(s.image_id), alt: s.name }),
    h('h3', {}, s.name), h('p', { class: 'prose' }, s.details || s.short),
    h('p', { class: 'meta' }, h('strong', {}, money(s.price_cents)), ' · ', duration(s.duration_min)),
    h('button', { class: 'btn', onclick: () => { d.close(); startBooking(s); } }, 'Agendar este serviço'));
  d.showModal();
}

function renderServices(category) {
  $('#services').replaceChildren(...site.services.filter(s => !category || s.category === category).map(s =>
    h('article', { class: 'card' },
      h('div', { class: 'card-img' }, h('img', { src: imgUrl(s.image_id), alt: s.name, loading: 'lazy' })),
      h('div', { class: 'card-body' },
        h('h3', {}, s.name), h('p', {}, s.short),
        h('div', { class: 'meta' }, h('strong', {}, money(s.price_cents)), h('span', {}, icon('clock'), duration(s.duration_min))),
        h('div', { class: 'card-actions' },
          h('button', { type: 'button', class: 'link', onclick: () => openDetails(s) }, 'Saiba mais'),
          h('button', { type: 'button', class: 'btn small', onclick: () => startBooking(s) }, 'Agendar'))))));
}

function galleryItem(g) {
  return h('button', { type: 'button', class: 'shot', onclick: () => {
    const d = $('#lightbox');
    d.replaceChildren(h('img', { src: imgUrl(g.image_id), alt: g.title }), h('p', {}, g.title),
      h('button', { class: 'close', 'aria-label': 'Fechar', onclick: () => d.close() }, icon('xmark')));
    d.showModal();
  } }, h('img', { src: imgUrl(g.image_id), alt: g.title || 'Trabalho de nail design', loading: 'lazy' }),
    g.title ? h('span', {}, g.title) : null);
}

const renderGallery = category => $('#gallery').replaceChildren(
  ...site.gallery.filter(g => !category || g.category === category).map(galleryItem));

function renderContact() {
  const s = site.settings;
  const box = (ic, title, ...kids) => h('div', { class: 'contact-card' }, icon(ic), h('h3', {}, title), ...kids);
  const digits = s.whatsapp.slice(2);
  $('#contact').replaceChildren(
    box('whatsapp', 'WhatsApp', h('p', {}, `(${digits.slice(0, 2)}) ${digits.slice(2, -4)}-${digits.slice(-4)}`),
      h('a', { class: 'btn small', href: waLink('Olá! Gostaria de tirar uma dúvida.'), target: '_blank', rel: 'noopener' }, 'Chamar agora')),
    box('instagram', 'Instagram', h('p', {}, 'Acompanhe os trabalhos mais recentes.'),
      h('a', { class: 'btn small', href: s.instagram, target: '_blank', rel: 'noopener' }, 'Abrir perfil')),
    box('location-dot', 'Onde atendemos',
      h('p', { class: 'prose' }, [s.studio_enabled === '1' ? (s.studio_address || 'No estabelecimento (endereço enviado na aprovação)') : null,
        s.home_enabled === '1' ? 'Atendimento em domicílio' : null].filter(Boolean).join('\n')),
      s.studio_maps ? h('a', { class: 'btn small', href: s.studio_maps, target: '_blank', rel: 'noopener' }, 'Ver no mapa') : null));
}

/* ---------- conta ---------- */
function setUser(u) {
  user = u;
  if (u) { csrf = u.csrf; if (!booking.phone) booking.phone = u.phone; }
  $('#account-label').textContent = u ? u.first_name : 'Minha conta';
}

function authForms(after) {
  let mode = 'login';
  const box = h('div', { class: 'auth' });
  const draw = () => {
    const creating = mode === 'register';
    const first = h('input', { name: 'first_name', required: true, maxLength: 40, autocomplete: 'given-name' });
    const last = h('input', { name: 'last_name', required: true, maxLength: 60, autocomplete: 'family-name' });
    const pass = h('input', { name: 'password', type: 'password', required: true, minLength: creating ? 8 : 1,
      maxLength: 100, autocomplete: creating ? 'new-password' : 'current-password' });
    const submit = h('button', { class: 'btn', type: 'submit' }, creating ? 'Criar conta' : 'Entrar');
    const tab = (m, label) => h('button', { type: 'button', class: 'chip' + (mode === m ? ' on' : ''), onclick: () => { mode = m; draw(); } }, label);
    box.replaceChildren(
      h('div', { class: 'chips' }, tab('login', 'Já tenho conta'), tab('register', 'Criar conta')),
      h('form', { onsubmit: e => {
        e.preventDefault();
        busy(submit, async () => {
          setUser(await api('/api/account/' + mode, { first_name: first.value, last_name: last.value, password: pass.value }));
          await renderAccount(); renderWizard(); if (after) after();
        });
      } },
        h('div', { class: 'row' }, field('Nome', first), field('Sobrenome', last)),
        field(creating ? 'Crie uma senha (mínimo 8 caracteres)' : 'Senha', pass), submit),
      creating ? null : h('p', { class: 'hint' }, 'Esqueceu a senha? ',
        h('a', { href: waLink('Olá! Esqueci a senha da minha conta no site. Meu nome é: '), target: '_blank', rel: 'noopener' },
          'Peça uma senha provisória pelo WhatsApp.')));
  };
  draw();
  return box;
}

function passwordForm(forced) {
  const current = h('input', { type: 'password', required: true, autocomplete: 'current-password' });
  const next = h('input', { type: 'password', required: true, minLength: 8, maxLength: 100, autocomplete: 'new-password' });
  const submit = h('button', { class: 'btn small', type: 'submit' }, 'Salvar nova senha');
  return h('form', { id: 'password-form', onsubmit: e => {
    e.preventDefault();
    busy(submit, async () => {
      setUser(await api('/api/account/password', { current: current.value, password: next.value }));
      toast('Senha alterada.'); await renderAccount(); renderWizard();
    });
  } }, field(forced ? 'Senha provisória' : 'Senha atual', current), field('Nova senha (mínimo 8 caracteres)', next), submit);
}

function changeForm(a, box) {
  const date = h('input', { type: 'date', required: true, min: site.today });
  const time = h('select', { required: true }, h('option', { value: '' }, 'Escolha a data'));
  const reason = h('input', { maxLength: 300 });
  const submit = h('button', { class: 'btn small', type: 'submit' }, 'Enviar pedido');
  date.addEventListener('change', () => busy(null, async () => {
    const r = await api(`/api/availability?service_id=${a.service_id}&location=${a.location}&date=${date.value}`);
    time.replaceChildren(h('option', { value: '' }, r.slots.length ? 'Escolha o horário' : 'Sem horários neste dia'),
      ...r.slots.map(s => h('option', { value: s }, s)));
  }));
  box.replaceChildren(h('form', { onsubmit: e => {
    e.preventDefault();
    busy(submit, async () => {
      await api(`/api/account/appointments/${a.id}/request-change`, { type: 'alteracao', date: date.value, time: time.value, reason: reason.value });
      toast('Pedido enviado. Aguarde a resposta da profissional.'); renderAccount();
    });
  } }, h('div', { class: 'row' }, field('Nova data', date), field('Novo horário', time)), field('Motivo (opcional)', reason), submit));
}

function appointmentCard(a) {
  const extra = h('div');
  const open = ['pendente', 'aguardando', 'confirmado'].includes(a.status);
  const code = h('input', { inputMode: 'numeric', pattern: '[0-9]{6}', maxLength: 6, required: true, autocomplete: 'one-time-code', placeholder: '000000' });
  const confirmBtn = h('button', { class: 'btn small', type: 'submit' }, 'Confirmar horário');
  return h('article', { class: 'appt' },
    h('div', { class: 'appt-head' }, h('h3', {}, a.service), h('span', { class: 'badge ' + a.status }, a.status_label)),
    h('p', {}, `${brDate(a.date)} às ${a.time} · ${a.location === 'domicilio' ? 'Em domicílio' : 'No estabelecimento'} · Protocolo ${a.protocol}`),
    a.status === 'aguardando' ? h('form', { class: 'code-form', onsubmit: e => {
      e.preventDefault();
      busy(confirmBtn, async () => {
        await api(`/api/account/appointments/${a.id}/confirm`, { code: code.value });
        toast('Horário confirmado!'); renderAccount();
      });
    } }, field('Código recebido no WhatsApp', code), confirmBtn) : null,
    a.request ? h('p', { class: 'hint' }, `Pedido de ${a.request} em análise.`) : null,
    open && !a.request ? h('div', { class: 'card-actions' },
      h('button', { type: 'button', class: 'link', onclick: () => changeForm(a, extra) }, 'Pedir outro horário'),
      h('button', { type: 'button', class: 'link danger', onclick: e => {
        if (!confirm('Pedir o cancelamento deste horário?')) return;
        busy(e.currentTarget, async () => {
          await api(`/api/account/appointments/${a.id}/request-change`, { type: 'cancelamento' });
          toast('Pedido de cancelamento enviado.'); renderAccount();
        });
      } }, 'Pedir cancelamento')) : null,
    extra);
}

async function renderAccount() {
  const box = $('#account');
  if (!user) { box.replaceChildren(authForms()); return; }
  const header = h('div', { class: 'appt-head' }, h('h3', {}, `Olá, ${user.first_name}!`),
    h('button', { type: 'button', class: 'link', onclick: e => busy(e.currentTarget, async () => {
      await api('/api/account/logout', {}); setUser(null); booking.phone = ''; booking.done = null;
      await renderAccount(); renderWizard();
    }) }, 'Sair'));
  if (user.must_change) {
    box.replaceChildren(header, h('p', { class: 'notice' }, 'Você entrou com uma senha provisória. Crie a sua para continuar.'), passwordForm(true));
    return;
  }
  await busy(null, async () => {
    const list = await api('/api/account/appointments');
    box.replaceChildren(header,
      ...(list.length ? list.map(appointmentCard) : [h('p', { class: 'hint' }, 'Você ainda não tem agendamentos.')]),
      h('details', {}, h('summary', {}, 'Trocar minha senha'), passwordForm(false)));
  });
}

/* ---------- agendamento ---------- */
const phoneOk = () => booking.phone.replace(/\D/g, '').length >= 10;

function stepError() {
  const b = booking;
  if (b.step === 0 && !b.service) return 'Escolha um serviço.';
  if (b.step === 1 && !user) return 'Entre ou crie sua conta.';
  if (b.step === 1 && user.must_change) return 'Crie sua nova senha em "Meus horários".';
  if (b.step === 1 && !phoneOk()) return 'Informe o WhatsApp com DDD.';
  if (b.step === 2 && !b.location) return 'Escolha onde quer ser atendida.';
  if (b.step === 2 && b.location === 'domicilio' && !(b.address.trim() && b.district.trim() && b.city.trim())) return 'Preencha endereço, bairro e cidade.';
  if (b.step === 3 && !b.date) return 'Escolha um dia.';
  if (b.step === 3 && !b.time) return 'Escolha um horário.';
  if (b.step === 4 && !b.consent) return 'Autorize o contato por WhatsApp.';
  return null;
}

function bound(key, props = {}, tag = 'input') {
  return h(tag, { ...props, value: booking[key], oninput: e => booking[key] = e.target.value });
}

function summaryBox(s) {
  return h('div', { class: 'summary' }, h('img', { src: imgUrl(s.image_id), alt: '' }),
    h('div', {}, h('h3', {}, s.name), h('p', {}, s.details || s.short),
      h('p', { class: 'meta' }, h('strong', {}, money(s.price_cents)), ' · Duração estimada: ', duration(s.duration_min))));
}

async function loadSlots() {
  const b = booking, date = b.date;
  b.slots = null; renderWizard();
  try {
    const r = await api(`/api/availability?service_id=${b.service.id}&location=${b.location}&date=${date}`);
    if (b.date !== date) return;
    b.slots = r.slots;
  } catch (e) { toast(e.message, 'err'); b.slots = []; }
  renderWizard();
}

function stepContent() {
  const b = booking, s = site.settings;
  if (b.step === 0) {
    return [h('h3', {}, 'Qual serviço você deseja?'),
      h('div', { class: 'choices' }, site.services.map(sv => h('button', {
        type: 'button', class: 'choice' + (b.service?.id === sv.id ? ' on' : ''), 'aria-pressed': String(b.service?.id === sv.id),
        onclick: () => { Object.assign(b, { service: sv, date: null, time: null }); if (!sv.home_ok && b.location === 'domicilio') b.location = null; renderWizard(); }
      }, h('b', {}, sv.name), h('span', {}, `${money(sv.price_cents)} · ${duration(sv.duration_min)}`)))),
      b.service ? summaryBox(b.service) : null];
  }
  if (b.step === 1) {
    return [summaryBox(b.service), h('h3', {}, 'Seus dados'),
      user ? h('div', {}, h('p', {}, 'Agendando como ', h('strong', {}, `${user.first_name} ${user.last_name}`), '.'),
        field('WhatsApp com DDD', bound('phone', { type: 'tel', inputMode: 'tel', autocomplete: 'tel', placeholder: '(11) 91234-5678', maxLength: 20, id: 'phone' })))
        : authForms()];
  }
  if (b.step === 2) {
    const option = (value, ic, title, text, enabled) => enabled ? h('button', {
      type: 'button', class: 'choice big' + (b.location === value ? ' on' : ''), 'aria-pressed': String(b.location === value), 'data-location': value,
      onclick: () => { Object.assign(b, { location: value, date: null, time: null }); renderWizard(); }
    }, icon(ic), h('b', {}, title), h('span', {}, text)) : null;
    let extra = null;
    if (b.location === 'estudio') {
      extra = h('div', { class: 'notice prose' }, s.studio_address || 'O endereço será enviado pelo WhatsApp na aprovação do horário.',
        s.studio_info ? '\n' + s.studio_info : '',
        s.studio_maps ? h('a', { href: s.studio_maps, target: '_blank', rel: 'noopener' }, '\nAbrir rota no mapa') : null);
    } else if (b.location === 'domicilio') {
      const marked = site.gallery.filter(g => g.home);
      extra = h('div', {},
        h('p', { class: 'notice prose' }, s.home_info, +s.home_fee_cents ? `\nTaxa de deslocamento: ${money(+s.home_fee_cents)}.` : ''),
        field('Endereço completo (rua, número, complemento)', bound('address', { autocomplete: 'street-address', maxLength: 200 })),
        h('div', { class: 'row' }, field('Bairro', bound('district', { maxLength: 200 })), field('Cidade', bound('city', { autocomplete: 'address-level2', maxLength: 200 }))),
        field('Ponto de referência', bound('reference', { maxLength: 200 })),
        field('Informações adicionais', bound('notes', { maxLength: 500, rows: 3 }, 'textarea')),
        h('h4', {}, 'Catálogo para escolher em casa'),
        h('div', { class: 'gallery mini' }, (marked.length ? marked : site.gallery).map(galleryItem)));
    }
    return [h('h3', {}, 'Onde será o atendimento?'),
      h('div', { class: 'choices two' },
        option('estudio', 'store', 'No estabelecimento', 'Você vem até a profissional.', s.studio_enabled === '1'),
        option('domicilio', 'house', 'Na minha casa', 'A profissional vai até você.', s.home_enabled === '1' && b.service.home_ok)),
      extra];
  }
  if (b.step === 3) {
    const cal = h('div', { class: 'cal', id: 'calendar' });
    const today = toDate(site.today);
    const last = new Date(today); last.setDate(last.getDate() + +s.max_days);
    b.month = b.month || new Date(today.getFullYear(), today.getMonth(), 1);
    calendar(cal, {
      month: b.month, selected: b.date,
      enabled: iso => {
        const d = toDate(iso);
        return iso >= site.today && iso <= isoDate(last) && (site.open_weekdays.includes((d.getDay() + 6) % 7) || site.special_dates.includes(iso));
      },
      onMonth: m => { b.month = m; renderWizard(); },
      onPick: iso => { b.date = iso; b.time = null; loadSlots(); }
    });
    let times = h('p', { class: 'hint' }, 'Selecione um dia para ver os horários.');
    if (b.date) {
      if (b.slots === null) times = h('p', { class: 'hint' }, 'Buscando horários...');
      else if (!b.slots.length) times = h('p', { class: 'hint' }, 'Sem horários livres neste dia para este serviço. Escolha outra data.');
      else times = h('div', { class: 'times', id: 'times' }, b.slots.map(t => h('button', {
        type: 'button', class: 'time' + (b.time === t ? ' on' : ''), 'aria-pressed': String(b.time === t),
        onclick: () => { b.time = t; renderWizard(); } }, t)));
    }
    return [h('h3', {}, 'Escolha um dia e um horário'), cal, b.date ? h('h4', {}, `Horários em ${brDate(b.date)}`) : null, times];
  }
  const line = (k, v) => [h('dt', {}, k), h('dd', {}, v)];
  const fee = b.location === 'domicilio' ? +s.home_fee_cents : 0;
  return [h('h3', {}, 'Revise antes de enviar'),
    h('dl', { class: 'review' },
      line('Cliente', `${user.first_name} ${user.last_name}`), line('WhatsApp', b.phone), line('Serviço', b.service.name),
      line('Valor', money(b.service.price_cents) + (fee ? ` + ${money(fee)} de deslocamento` : '')),
      line('Duração', duration(b.service.duration_min)), line('Data', brDate(b.date)), line('Horário', b.time),
      line('Atendimento', b.location === 'domicilio' ? `Em domicílio: ${b.address}, ${b.district}, ${b.city}` : 'No estabelecimento')),
    h('input', { class: 'trap', tabIndex: -1, autocomplete: 'off', 'aria-hidden': 'true', oninput: e => b.website = e.target.value }),
    h('label', { class: 'check' }, h('input', { type: 'checkbox', id: 'consent', checked: b.consent, onchange: e => b.consent = e.target.checked }),
      h('span', {}, 'Autorizo receber mensagens sobre este agendamento no WhatsApp e o uso destes dados para o atendimento.'))];
}

function renderWizard() {
  if (!site) return;
  const b = booking;
  $('#steps').replaceChildren(...STEPS.map((name, i) => h('li', { class: i === b.step ? 'on' : i < b.step ? 'done' : '' },
    h('i', {}, String(i + 1)), h('span', {}, name))));
  const body = $('#step-body');
  if (b.done) {
    $('.wizard-nav').hidden = true;
    body.replaceChildren(h('div', { class: 'success' }, h('div', { class: 'seal' }, icon('check')),
      h('h3', {}, 'Solicitação enviada!'),
      h('p', {}, `Protocolo ${b.done}. Seu horário está pendente: quando a profissional aprovar, você receberá um código no WhatsApp para confirmar em "Meus horários".`),
      h('div', { class: 'actions center' }, h('a', { class: 'btn', href: '#meu-horario' }, 'Ver meus horários'),
        h('button', { type: 'button', class: 'btn outline', onclick: () => {
          Object.assign(b, { step: 0, service: null, date: null, time: null, done: null, consent: false }); renderWizard(); } }, 'Novo agendamento'))));
    return;
  }
  $('.wizard-nav').hidden = false;
  body.replaceChildren(...stepContent().filter(Boolean));
  $('#back').hidden = b.step === 0;
  $('#next').textContent = b.step === STEPS.length - 1 ? 'Enviar solicitação' : 'Continuar';
}

function goTo(step) {
  booking.step = step;
  renderWizard();
  $('#wizard').scrollIntoView({ block: 'start' });
}

$('#back').addEventListener('click', () => goTo(booking.step - 1));
$('#next').addEventListener('click', e => {
  const problem = stepError();
  if (problem) return toast(problem, 'err');
  const b = booking;
  if (b.step < STEPS.length - 1) return goTo(b.step + 1);
  busy(e.currentTarget, async () => {
    try {
      const r = await api('/api/appointments', {
        service_id: b.service.id, phone: b.phone, location: b.location, date: b.date, time: b.time,
        address: b.address, district: b.district, city: b.city, reference: b.reference, notes: b.notes,
        consent: b.consent, website: b.website });
      b.done = r.protocol;
      renderWizard(); renderAccount();
    } catch (err) {
      if (err.status === 409) { b.time = null; goTo(3); loadSlots(); }
      throw err;
    }
  });
});

/* ---------- navegação ---------- */
const menuBtn = $('#menu-btn');
const setMenu = open => { $('#menu').classList.toggle('open', open); menuBtn.setAttribute('aria-expanded', String(open)); };
menuBtn.addEventListener('click', () => setMenu(menuBtn.getAttribute('aria-expanded') !== 'true'));
$('#menu').addEventListener('click', e => { if (e.target.closest('a')) setMenu(false); });
const spy = new IntersectionObserver(entries => entries.forEach(en => {
  if (en.isIntersecting) $$('#menu > a').forEach(a => a.classList.toggle('on', a.hash === '#' + en.target.id));
}), { rootMargin: '-45% 0px -50% 0px' });
$$('main > section').forEach(s => spy.observe(s));
const reveal = new IntersectionObserver(entries => entries.forEach(en => {
  if (en.isIntersecting) { en.target.classList.add('in'); reveal.unobserve(en.target); }
}));
$$('.reveal').forEach(el => reveal.observe(el));
// o botão flutuante não deve cobrir o calendário nem os formulários
new IntersectionObserver(([en]) => $('.fab').hidden = en.isIntersecting, { rootMargin: '-30% 0px -30% 0px' }).observe($('#agendar'));
$$('dialog').forEach(d => d.addEventListener('click', e => { if (e.target === d) d.close(); }));
$('#year').textContent = new Date().getFullYear();

(async () => {
  await busy(null, async () => {
    const [data, acc] = await Promise.all([api('/api/public'), api('/api/account')]);
    site = data;
    setUser(acc.user);
    socials();
    $('#about-text').textContent = site.settings.about;
    $$('[data-guide]').forEach(p => p.textContent = site.settings[p.dataset.guide]);
    const uniq = list => [...new Set(list.map(x => x.category).filter(Boolean))];
    chips($('#service-filters'), uniq(site.services), renderServices);
    chips($('#gallery-filters'), uniq(site.gallery), renderGallery);
    renderServices(); renderGallery(); renderContact(); renderWizard();
    await renderAccount();
    if (location.hash) $(location.hash)?.scrollIntoView();
  });
})();
