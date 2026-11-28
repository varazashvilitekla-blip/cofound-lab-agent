/* CoFound Lab — single-page frontend (no build step). */
'use strict';

// ------------------------------------------------------------------ helpers
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const app = $('#app');
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const initials = (n) => String(n || '?').trim().split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase();
const MONTHS = ['იან', 'თებ', 'მარ', 'აპრ', 'მაი', 'ივნ', 'ივლ', 'აგვ', 'სექ', 'ოქტ', 'ნოე', 'დეკ'];
const MONTHS_EN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const fmtDate = (d) => { if (!d) return ''; const x = new Date(String(d).slice(0, 10)); return isNaN(x) ? d : `${x.getUTCDate()} ${(LANG === 'en' ? MONTHS_EN : MONTHS)[x.getUTCMonth()]}`; };
const daysBetween = (a, b) => Math.round((new Date(b) - new Date(a)) / 864e5);
const todayISO = () => new Date().toISOString().slice(0, 10);
let ME = null;
let META = { roles: [], goals: [], hours: [] };

// ------------------------------------------------------------------ language (KA / EN)
let LANG = (() => { try { return localStorage.getItem('cl_lang') || 'ka'; } catch (_) { return 'ka'; } })();
const L = (ka, en) => (LANG === 'en' ? en : ka);
const GEO = /[ა-ჿ]/;
let TR_RE = null;
function tr(s) {
  if (LANG !== 'en' || !s || !GEO.test(s)) return s;
  if (!TR_RE) {
    const keys = Object.keys(window.EN_DICT || {}).sort((a, b) => b.length - a.length)
      .map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    TR_RE = new RegExp(`(?<![\\u10D0-\\u10FF])(${keys.join('|')})(?![\\u10D0-\\u10FF])`, 'g');
  }
  const out = s.replace(TR_RE, (m) => window.EN_DICT[m]);
  return GEO.test(out) ? s : out; // never show half-translated text
}
const skip = (el) => !el || el.closest('[data-nt], textarea, script, style');
function trText(n) { if (!skip(n.parentElement)) { const v = tr(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; } }
function trTree(root) {
  if (LANG !== 'en') return;
  if (root.nodeType === 3) return trText(root);
  if (root.nodeType !== 1 || skip(root)) return;
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) trText(n);
  for (const el of [root, ...root.querySelectorAll('[placeholder],[title],[alt]')]) {
    for (const a of ['placeholder', 'title', 'alt']) if (el.hasAttribute?.(a)) { const v = tr(el.getAttribute(a)); if (v !== el.getAttribute(a)) el.setAttribute(a, v); }
  }
}
new MutationObserver((muts) => {
  if (LANG !== 'en') return;
  for (const m of muts) {
    if (m.type === 'characterData') trText(m.target);
    else m.addedNodes.forEach(trTree);
  }
}).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
const TITLE_KA = document.title;
function setLang(l) {
  LANG = l; try { localStorage.setItem('cl_lang', l); } catch (_) { /* private mode */ }
  document.documentElement.lang = l;
  document.title = l === 'en' ? tr(TITLE_KA) : TITLE_KA;
  route();
}
const langBtn = (cls = '') => `<button type="button" class="lang ${cls}" data-lang data-nt title="${LANG === 'en' ? 'ქართული' : 'English'}">${LANG === 'en' ? 'ქარ' : 'EN'}</button>`;
document.addEventListener('click', (e) => { if (e.target.closest('[data-lang]')) { e.preventDefault(); setLang(LANG === 'en' ? 'ka' : 'en'); } });

function toast(msg) {
  const t = document.createElement('div'); t.className = 'toast'; t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), 3200);
}

async function api(path, { method = 'GET', body, form } = {}) {
  const headers = {};
  const token = localStorage.getItem('cl_token');
  if (token) headers.Authorization = 'Bearer ' + token;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
  const r = await fetch('/api' + path, { method, headers, body: payload });
  let data = null;
  try { data = await r.json(); } catch (_) { /* empty */ }
  if (r.status === 401) { localStorage.removeItem('cl_token'); ME = null; if (!location.hash.startsWith('#/login')) go('#/login'); throw new Error(data?.detail || 'შედი ანგარიშზე'); }
  if (!r.ok) throw new Error(data?.detail || 'შეცდომა სერვერზე');
  return data;
}
const go = (h) => { if (location.hash === h) route(); else location.hash = h; };

// Minimal, safe markdown for AI replies: escape first, then bold, lists, tables, breaks.
function md(text) {
  const lines = esc(text).split('\n');
  let html = '', inList = false, table = [];
  const flushTable = () => {
    if (!table.length) return;
    const rows = table.filter((r) => !/^\|\s*-/.test(r));
    html += '<table>' + rows.map((r, i) => '<tr>' + r.replace(/^\||\|$/g, '').split('|').map((c) => (i ? '<td>' : '<th>') + c.trim() + (i ? '</td>' : '</th>')).join('') + '</tr>').join('') + '</table>';
    table = [];
  };
  for (const l of lines) {
    if (/^\s*\|/.test(l)) { table.push(l.trim()); continue; } else flushTable();
    if (/^\s*[-*•]\s+/.test(l)) { if (!inList) { html += '<ul>'; inList = true; } html += '<li>' + l.replace(/^\s*[-*•]\s+/, '') + '</li>'; continue; }
    if (inList) { html += '</ul>'; inList = false; }
    html += l.trim() ? l.replace(/^#+\s*/, '') + '<br>' : '<br>';
  }
  flushTable(); if (inList) html += '</ul>';
  return html.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
}

// ------------------------------------------------------------------ icons (lucide-style)
const P = {
  home: '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1.2-4.4A8 8 0 1 1 21 12z"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c1-3.5 3.5-5.5 6.5-5.5s5.5 2 6.5 5.5"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7M18 14.6c1.8.7 3 2.5 3.5 5.4"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 1-1 1.7v.5"/><circle cx="12" cy="17" r=".6" fill="currentColor"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
  sparkle: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
  send: '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4z"/>',
  check: '<path d="m5 12 5 5L20 7"/>',
  checkc: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  cal: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  pin: '<path d="M12 21s-7-6.1-7-11a7 7 0 0 1 14 0c0 4.9-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  file: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h5"/>',
  pencil: '<path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
  handshake: '<path d="m11 17 2 2a1 1 0 1 0 3-3"/><path d="m14 14 2.5 2.5a1 1 0 1 0 3-3l-3.9-3.9a2 2 0 0 0-2.8 0l-.9.9a1.4 1.4 0 1 1-2-2l2.8-2.8a3.3 3.3 0 0 1 4 .5L21 9.5"/><path d="M3 10.5 7.5 6M7 11.5l3 3M3 10.5l4 4a1 1 0 1 0 3-3"/>',
  star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9z"/>',
  shield: '<path d="M12 3 4 6v6c0 4.5 3.4 8.3 8 9 4.6-.7 8-4.5 8-9V6z"/><path d="m9 12 2 2 4-4"/>',
  rocket: '<path d="M5 15c-1.5 1.3-2 4-2 6 2 0 4.7-.5 6-2M9 13l2 2M14 3c3 0 7 4 7 7-2 2-5 5-8 7l-6-6c2-3 5-6 7-8z"/><circle cx="15" cy="9" r="1.5"/>',
  bulb: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2V17h5v-1.1c0-.8.4-1.5 1-2A6 6 0 0 0 12 3z"/>',
  board: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M15 4v16"/>',
};
const I = (n, cls = '') => `<svg class="i ${cls}" viewBox="0 0 24 24">${P[n] || ''}</svg>`;

// ------------------------------------------------------------------ router
const routes = [
  [/^#?\/?$/, landing], [/^#\/signup$/, () => authPage('signup')], [/^#\/login$/, () => authPage('login')],
  [/^#\/onboarding$/, onboarding, true], [/^#\/home$/, home, true], [/^#\/search$/, search, true],
  [/^#\/chat(?:\/(\w[\w-]*))?$/, chat, true], [/^#\/projects$/, projects, true], [/^#\/project\/([\w-]+)$/, project, true],
  [/^#\/review\/([\w-]+)\/(.+)$/, reviewPage, true], [/^#\/decision\/([\w-]+)$/, decisionPage, true],
  [/^#\/profile(?:\/(.+))?$/, profilePage, true], [/^#\/settings$/, settings, true], [/^#\/help$/, helpPage],
  [/^#\/rules$/, rulesPage],
];

async function route() {
  closeAI();
  document.documentElement.lang = LANG;
  if (LANG === 'en') document.title = tr(TITLE_KA);
  const h = location.hash || '#/';
  for (const [re, fn, auth] of routes) {
    const m = h.match(re);
    if (!m) continue;
    if (!auth && !ME && localStorage.getItem('cl_token') && /help|rules/.test(h)) { try { ME = await api('/me'); META = await api('/meta'); } catch (_) { /* public */ } }
    if (auth) {
      if (!localStorage.getItem('cl_token')) return go('#/login');
      if (!ME) { try { ME = await api('/me'); META = await api('/meta'); } catch (e) { return; } }
      if (!ME.profile && !/onboarding|settings|help/.test(h)) return go('#/onboarding');
    }
    window.scrollTo(0, 0);
    try { await fn(...m.slice(1).map((x) => x && decodeURIComponent(x))); if (!$('.side') && !$('.topbar')) app.insertAdjacentHTML('beforeend', langBtn('float')); }
    catch (e) { console.error(e); if (!String(e.message).includes('შედი')) app.innerHTML = shell(`<div class="card"><p class="err">${esc(e.message)}</p></div>`); }
    return;
  }
  landing();
}
window.addEventListener('hashchange', route);

// ------------------------------------------------------------------ app shell (sidebar)
const NAV = [['home', 'მთავარი', 'home'], ['search', 'ძებნა', 'search'], ['chat', 'ჩატი', 'chat'],
  ['projects', 'პროექტები', 'folder'], ['profile', 'პროფილი', 'user']];
function shell(content, active = '', badges = {}) {
  const item = ([k, label, ic]) => `<a class="nav ${active === k ? 'on' : ''}" href="#/${k}">${I(ic)}<span>${label}</span>${badges[k] ? `<span class="badge">${badges[k]}</span>` : ''}</a>`;
  return `<div class="shell"><aside class="side">
      <a class="logo" href="#/home" title="CoFound Lab"><img src="/static/img/logo-light.png" alt="CoFound Lab"></a>
      <nav>${NAV.map(item).join('')}</nav>
      <nav class="bottom"><a class="nav" href="#" data-lang>${I('globe')}<span data-nt>${LANG === 'en' ? 'ქართ.' : 'English'}</span></a>${item(['help', 'დახმარება', 'help'])}${item(['settings', 'პარამეტრები', 'settings'])}
        <a class="nav" href="#" id="logout">${I('logout')}<span>გასვლა</span></a></nav>
    </aside><main class="main">${content}</main></div>`;
}
document.addEventListener('click', (e) => {
  if (e.target.closest('#logout')) { e.preventDefault(); localStorage.removeItem('cl_token'); ME = null; go('#/'); }
});
async function badges() {
  try { const m = await api('/matches'); const n = m.filter((x) => x.incoming && x.status === 'pending').length; return n ? { chat: n } : {}; }
  catch (_) { return {}; }
}

// ------------------------------------------------------------------ landing
const FAQ = [
  ['რა არის საცდელი პროექტი?', '1–14 დღიანი პატარა პროექტი, რომელსაც AI ადგენს თქვენი როლებისა და უნარების მიხედვით. ის თქვენს რეალურ იდეას არ ეხება: მისი მიზანი ერთად მუშაობის შემოწმებაა.'],
  ['არის თუ არა CoFound Lab უფასო?', 'MVP ეტაპზე პლატფორმა უფასოა.'],
  ['როგორ იქმნება პროექტი?', 'დავალების დიზაინერი (AI) იღებს ორივეს პროფილს, ირჩევს შაბლონს, ითვალისწინებს საქართველოს უქმე დღეებს და ადგენს დავალებებს თანაბარი დატვირთვით. პროექტი იწყება მხოლოდ მაშინ, როცა ორივე დაადასტურებს.'],
  ['რივიუები მართლა ანონიმურია?', 'ავტორის სახელი არასოდეს ჩანს. რივიუ იხსნება მხოლოდ მაშინ, როცა ყველამ შეავსო ან 3 დღე გავიდა, ამიტომ ერთმანეთის პასუხზე რეაგირება შეუძლებელია. გაგზავნილი რივიუ არ იცვლება.'],
  ['რა ხდება საცდელი პროექტის შემდეგ?', 'თითოეული ანონიმურად პასუხობს: „გააგრძელებდი?“. თუ ორივე „კი“-ს იტყვის, ერთად აგრძელებთ. თუ არა, გამოცდილება და რივიუები შენს პროფილზე რჩება.'],
];
function landing() {
  const authed = !!localStorage.getItem('cl_token');
  app.innerHTML = `
  <header class="topbar"><a href="#/"><img src="/static/img/logo-dark.png" alt="CoFound Lab"></a>
    <div class="links">${langBtn()}<a href="#how">როგორ მუშაობს</a><a href="#why">რატომ საცდელი პროექტი</a><a href="#faq">კითხვები</a>
      ${authed ? '<a class="btn sm" href="#/home">ჩემი სივრცე</a>' : '<a href="#/login">შესვლა</a><a class="btn sm" href="#/signup">დაწყება</a>'}</div></header>
  <section class="hero">
    <div><h1>სანამ პარტნიორს აირჩევ, მასთან ერთად იმუშავე</h1>
      <p>შეამოწმე რეალური თანამშრომლობა AI-ის მიერ შედგენილ საცდელ პროექტზე, სანამ ვალდებულებას აიღებ.</p>
      <div class="row" style="margin:24px 0"><a class="btn light" href="#/signup">დაწყება</a><a class="btn outline-light" href="#how">როგორ მუშაობს</a></div>
      <p class="small" style="opacity:.8">1–14 დღიანი საცდელი პროექტი · ანონიმური რივიუ · უფასო დაწყება</p></div>
    <div>${mockBoard()}</div>
  </section>
  <section class="section" id="why">
    <div class="grid" style="grid-template-columns:repeat(3,1fr)">
      ${[['users', 'პროფილი არ კმარა', 'რეზიუმე გეუბნება, რა იცის ადამიანმა. ის არ გეუბნება, როგორ მუშაობს ვადის მოახლოებისას.'],
        ['alert', 'კონფლიქტი ძვირი ჯდება', 'თანადამფუძნებლებს შორის უთანხმოება სტარტაპის დახურვის ერთ-ერთი ხშირი მიზეზია.'],
        ['handshake', 'ერთად მუშაობა ყველაფერს აჩენს', 'ორ კვირაში ჩანს, ვინ ასრულებს დაპირებას და როგორ იქცევა პირობების შეცვლისას.']]
        .map(([ic, t, d]) => `<div class="card"><div class="row" style="color:var(--brick)">${I(ic)}<h3 style="margin:0;color:var(--ink)">${t}</h3></div><p class="muted" style="margin-top:8px">${d}</p></div>`).join('')}
    </div>
  </section>
  <section class="section" id="how"><h2 class="big">როგორ მუშაობს</h2>
    <div class="steps">${[['search', 'იპოვე', 'მოძებნე ადამიანები როლით, უნარებით და მიზნით'], ['handshake', 'დაუკავშირდი', 'გაუგზავნე მოწვევა; ჩატი იხსნება, როცა ორივე თანახმაა'],
      ['board', 'იმუშავეთ ერთად', 'AI ადგენს 7–14 დღიან საცდელ პროექტს'], ['checkc', 'გადაწყვიტე', 'ანონიმური რივიუ, მერე ორმხრივი გადაწყვეტილება']]
      .map(([ic, t, d], i) => `<div class="card step center"><span class="num">${i + 1}</span><div style="margin:14px 0;color:var(--green)">${I(ic).replace('class="i ', 'style="width:44px;height:44px" class="i ')}</div><h3>${t}</h3><p class="muted small">${d}</p></div>`).join('')}</div>
  </section>
  <section class="section split">
    <div>${mockBoard(true)}</div>
    <div><h2 style="font-size:1.8rem;color:var(--green)">რეალური პროექტი და არა უბრალოდ ყავაზე საუბარი</h2>
      <ul class="checks">${['AI ადგენს პროექტს თქვენი მიზნებისა და როლების მიხედვით', 'ერთად მუშაობთ Project Room-ში: To do → In progress → Done',
        'AI ასისტენტი გეუბნებათ, რა დარჩა, და ვადების შეცვლაშიც გეხმარებათ', 'შუა გზაზე პირობები იცვლება: ასე ჩანს, როგორ რეაგირებს გუნდი']
        .map((t) => `<li>${I('checkc')}<span>${t}</span></li>`).join('')}</ul></div>
  </section>
  <section class="section split">
    <div><h2 style="font-size:1.8rem;color:var(--green)">შენი პროფილი ყოველ პროექტთან ერთად იზრდება</h2>
      <ul class="checks">${['აჩვენე რეალური თანამშრომლობა და არა მხოლოდ სიტყვები', 'მიიღე ანონიმური უკუკავშირი კომუნიკაციაზე, საიმედოობაზე და შედეგზე',
        'მაჩვენებლები მხოლოდ ობიექტური მონაცემებით ითვლება: შესრულებული დავალებები და ვადები']
        .map((t) => `<li>${I('checkc')}<span>${t}</span></li>`).join('')}</ul></div>
    <div class="card"><div class="row"><span class="avatar">მს</span><div><b>მაგალითი</b><div class="muted small">პროდუქტის დიზაინერი</div></div></div>
      <div class="stats" style="grid-template-columns:repeat(3,1fr);margin-top:14px">
        <div class="stat"><b>3</b><span class="small muted">საცდელი პროექტი</span></div><div class="stat"><b>18/21</b><span class="small muted">დავალება დროზე</span></div><div class="stat"><b>2/3</b><span class="small muted">გააგრძელებდა</span></div></div>
      <p class="small muted" style="margin-top:12px">ილუსტრაცია. რეალურ პროფილზე რიცხვები დაფიდან ითვლება.</p></div>
  </section>
  <section class="band"><div class="grid" style="grid-template-columns:1fr 1fr;max-width:1100px;margin:0 auto">
    ${[['bulb', 'მაქვს იდეა და თანადამფუძნებელს ვეძებ', ['იპოვე სწორი ადამიანი ერთად მუშაობით', 'შეამოწმე, როგორ მუშაობთ ზეწოლის ქვეშ', 'გადაწყვიტე ფაქტებზე დაყრდნობით'], 'თანადამფუძნებლის პოვნა'],
      ['users', 'მინდა სტარტაპში ჩართვა', ['იმუშავე რეალურ ამოცანებზე', 'აჩვენე, რას აკეთებ, და არა მხოლოდ რეზიუმე', 'იპოვე გუნდი, რომელიც გიღირს'], 'შესაძლებლობების ნახვა']]
      .map(([ic, t, l, b]) => `<div class="card"><div class="row" style="align-items:start">${I(ic).replace('class="i ', 'style="width:40px;height:40px;color:var(--brick)" class="i ')}<div><h3>${t}</h3><ul class="checks">${l.map((x) => `<li>${I('checkc')}<span class="small">${x}</span></li>`).join('')}</ul><a class="btn sm" href="#/signup">${b}</a></div></div></div>`).join('')}
  </div></section>
  <section class="section faq" id="faq" style="max-width:820px"><h2 class="big">ხშირი კითხვები</h2>
    ${FAQ.map(([q, a], i) => `<details ${i ? '' : 'open'}><summary>${q}</summary><p>${a}</p></details>`).join('')}</section>
  <section class="band center"><h2 style="color:var(--paper);font-size:1.8rem">იპოვე პარტნიორი, ვისთანაც უკვე გიმუშავია</h2><a class="btn light" href="#/signup">დაწყება</a></section>
  <footer class="site"><div><b>CoFound Lab</b><div class="small" style="opacity:.7">შეამოწმე თანამშრომლობა. ააშენე ნდობით.</div></div>
    <div class="row wrap"><a href="#/help">დახმარება</a><a href="#/rules">წესები და კონფიდენციალურობა</a></div><div class="small" style="opacity:.7">© 2026 CoFound Lab</div></footer>`;
}
function mockBoard(withAI) {
  const c = (t, n) => `<div class="mock-card">${t}<div class="row" style="gap:6px;margin-top:4px"><span class="avatar sm">${n}</span></div></div>`;
  return `<div class="mock-board" ${withAI ? 'style="transform:none"' : ''}><div class="row space" style="margin-bottom:10px"><b>Project Room</b><span class="row" style="gap:4px"><span class="avatar sm">ნ</span><span class="avatar sm brick">ლ</span></span></div>
    <div class="cols"><div><div class="small muted">To do · 2</div>${c('პრობლემის აღწერა', 'ნ')}${c('კონკურენტები', 'ლ')}</div>
    <div><div class="small muted">In progress · 1</div>${c('მომხმარებლის გამოკითხვა', 'ნ')}</div>
    <div><div class="small muted">Done · 2</div>${c('პროექტის ბრიფი ✓', 'ლ')}${c('5 ინტერვიუ ✓', 'ნ')}</div></div>
    <div class="ai-msg" style="margin-top:8px;display:flex;gap:8px;align-items:center">${I('sparkle')}<span class="small"><b>AI ასისტენტი:</b> შემდეგი ნაბიჯი: გამოკითხვის დასრულება</span></div></div>`;
}

// ------------------------------------------------------------------ auth
function authPage(mode) {
  const signup = mode === 'signup';
  app.innerHTML = `<div class="auth"><div class="left"><a href="#/"><img src="/static/img/logo-light.png" alt="CoFound Lab" style="height:54px"></a>
      <h1>იმუშავე ერთად, სანამ პარტნიორს აირჩევ.</h1>
      <p style="font-size:1.1rem;opacity:.85">სცადე 1–14 დღიანი სპრინტი პოტენციურ თანადამფუძნებელთან და ნახე, როგორ მუშაობთ სინამდვილეში.</p>
      <ul>${[['users', 'რეალური თანამშრომლობა და არა მხოლოდ პროფილი'], ['sparkle', 'AI-ის მიერ შედგენილი საცდელი პროექტი'], ['shield', 'დადასტურებული თანამშრომლობის ისტორია პროფილზე']]
        .map(([i, t]) => `<li>${I(i)}<span>${t}</span></li>`).join('')}</ul></div>
    <div class="right"><h1>${signup ? 'შექმენი ანგარიში' : 'შესვლა'}</h1>
      <p>${signup ? 'უკვე გაქვს ანგარიში? <a href="#/login">შესვლა</a>' : 'ჯერ არ გაქვს ანგარიში? <a href="#/signup">რეგისტრაცია</a>'}</p>
      <form id="f">${signup ? '<label class="lbl">სახელი და გვარი *</label><input class="input" name="name" required autocomplete="name">' : ''}
        <label class="lbl">ელფოსტა *</label><input class="input" name="email" type="email" required autocomplete="email" placeholder="you@example.com">
        <label class="lbl">პაროლი *</label><input class="input" name="password" type="password" required minlength="8" autocomplete="${signup ? 'new-password' : 'current-password'}">
        ${signup ? '<p class="field-hint">მინიმუმ 8 სიმბოლო</p><label class="row small" style="margin:14px 0"><input type="checkbox" name="agree" required> ვეთანხმები <a href="#/rules" target="_blank">წესებს და კონფიდენციალურობის პოლიტიკას</a></label>' : ''}
        <div class="err" id="err"></div>
        <button class="btn block" style="margin-top:12px">${signup ? 'ანგარიშის შექმნა' : 'შესვლა'}</button>
        ${signup ? '<p class="muted small" style="margin-top:10px">შემდეგი ნაბიჯი: პროფილის შევსება 3 წუთში</p>' : ''}</form></div></div>`;
  $('#f').onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    const btn = $('button', e.target); btn.disabled = true;
    try {
      const r = await api(signup ? '/signup' : '/login', { method: 'POST', body: fd });
      localStorage.setItem('cl_token', r.token); ME = null; go(signup ? '#/onboarding' : '#/home');
    } catch (err) { $('#err').textContent = err.message; btn.disabled = false; }
  };
}

// ------------------------------------------------------------------ onboarding (Profile Assistant)
let draftState = null;
function onboarding() {
  const step = draftState ? 2 : 1;
  const stepper = (n) => `<div class="stepper">${[1, 2, 3].map((i) => `<span class="dot ${i < n ? 'done' : i === n ? 'cur' : ''}">${i < n ? '✓' : i}</span>${i < 3 ? '<span class="bar"></span>' : ''}`).join('')}<span class="muted" style="margin-left:8px">ნაბიჯი ${n} / 3</span></div>`;
  if (step === 1) {
    app.innerHTML = `<div class="onb"><a href="#/"><img src="/static/img/logo-dark.png" style="height:36px" alt="CoFound Lab"></a>${stepper(1)}
      <h1 class="center" style="font-size:2.4rem;color:var(--green)">შევქმნათ შენი პროფილი</h1>
      <p class="center muted">აირჩიე, როგორ დაიწყებ. ყველაფრის შეცვლა მოგვიანებით შეიძლება.</p>
      <div class="opt-cards" style="margin-top:24px">
        <div class="card">${I('file')}<h2 style="color:var(--green);margin-top:12px">ატვირთე CV</h2>
          <p class="muted">ატვირთე PDF და AI შეავსებს პროფილს. შენახვამდე ყველაფერს თავად შეამოწმებ.</p>
          <label class="drop" id="drop">ჩააგდე CV აქ ან <u>აირჩიე ფაილი</u><div class="small muted">PDF, მაქს. 10 MB</div><input type="file" accept="application/pdf" id="cv" hidden></label>
          <details class="small" style="text-align:left"><summary class="muted" style="cursor:pointer">ან ჩასვი ტექსტი (მაგ. LinkedIn-ის About და Experience)</summary>
            <textarea class="input" id="cvtext" placeholder="ჩასვი ტექსტი..."></textarea><button class="btn sm" id="fromText" style="margin-top:8px">შევსება ტექსტიდან</button></details>
          <span class="pill brick" style="margin-top:12px">უფრო სწრაფია · დაახლ. 1 წუთი</span><div class="err" id="err"></div></div>
        <div class="card">${I('pencil')}<h2 style="color:var(--green);margin-top:12px">ხელით შევსება</h2>
          <p class="muted">შეიყვანე როლი, უნარები და მიზნები თავად.</p>
          <button class="btn ghost block" id="manual" style="margin:24px 0 16px">ხელით დაწყება</button><span class="pill">დაახლ. 3 წუთი</span></div></div>
      <p class="center muted small" style="margin-top:24px">${I('lock')} CV მხოლოდ პროფილის შესავსებად გამოიყენება და არავისთან არ ზიარდება. ფაილი დამუშავების შემდეგ იშლება.</p></div>`;
    const run = async (form) => {
      $('#err').innerHTML = '<span class="spinner"></span> AI კითხულობს...';
      try { draftState = await api('/profile/extract', { method: 'POST', form }); onboarding(); }
      catch (e) { $('#err').textContent = e.message; }
    };
    const pick = (f) => { if (!f) return; if (f.size > 10e6) { $('#err').textContent = 'ფაილი 10 MB-ზე დიდია.'; return; } const fd = new FormData(); fd.append('file', f); run(fd); };
    $('#cv').onchange = (e) => pick(e.target.files[0]);
    const d = $('#drop');
    d.ondragover = (e) => { e.preventDefault(); d.classList.add('over'); };
    d.ondragleave = () => d.classList.remove('over');
    d.ondrop = (e) => { e.preventDefault(); d.classList.remove('over'); pick(e.dataTransfer.files[0]); };
    $('#fromText').onclick = () => { const t = $('#cvtext').value.trim(); if (!t) return; const fd = new FormData(); fd.append('text', t); run(fd); };
    $('#manual').onclick = () => { draftState = { draft: { name: ME.name, email: ME.email, skills: [], languages: [] }, ai_fields: [] }; onboarding(); };
    return;
  }
  const { draft, ai_fields } = draftState;
  const P0 = ME.profile || {};
  const v = (k) => esc(P0[k] || (Array.isArray(draft[k]) ? draft[k].join(', ') : draft[k]) || '');
  const ai = (k) => (ai_fields.includes(k) ? '<span class="ai-tag">AI</span>' : '');
  const miss = (k) => (!ai_fields.includes(k) && !P0[k] ? '<p class="field-hint">CV-ში ვერ ვიპოვე. გთხოვ, შეავსე.</p>' : '');
  const choices = (name, opts, cur) => `<div class="row" data-group="${name}">${opts.map((o) => `<button type="button" class="choice ${cur === o ? 'on' : ''}" data-v="${esc(o)}">${esc(o)}</button>`).join('')}</div><input type="hidden" name="${name}" value="${esc(cur || '')}">`;
  app.innerHTML = `<div class="onb">${stepper(2)}
    ${ai_fields.length ? `<div class="banner info">${I('sparkle')}<span>AI-მ შენი პროფილი CV-დან შეავსო. ყველაფერი შეამოწმე და გაასწორე, რაც არასწორია. <b>AI</b> ნიშნით მონიშნული ველები CV-დანაა.</span></div>` : ''}
    <h1 style="margin-top:20px">შეამოწმე პროფილი</h1>
    <form id="pf">
      <label class="lbl">სახელი და გვარი ${ai('name')}</label><input class="input" name="name" value="${v('name')}" required>
      <label class="lbl">ელფოსტა</label><input class="input" name="email" type="email" value="${v('email')}" required>
      <label class="lbl">როლი ${ai('role')}</label><select class="input" name="role" required><option value="">აირჩიე...</option>${META.roles.map((r) => `<option value="${r}" ${(P0.role || draft.role) === r ? 'selected' : ''}>${r}</option>`).join('')}</select>${miss('role')}
      <label class="lbl">უნარები ${ai('skills')}</label><input class="input" name="skills" value="${v('skills')}" placeholder="მძიმით გამოყავი: Figma, SMM, Python" required><p class="muted small">3–10 უნარი, მძიმით</p>
      <label class="lbl">გამოცდილება ${ai('experience')}</label><textarea class="input" name="bio" maxlength="300">${esc(P0.bio || draft.experience || '')}</textarea>
      <div class="grid" style="grid-template-columns:1fr 1fr"><div><label class="lbl">უნივერსიტეტი ${ai('university')}</label><input class="input" name="university" value="${v('university')}"></div>
        <div><label class="lbl">LinkedIn ${ai('linkedin')}</label><input class="input" name="linkedin" value="${v('linkedin')}" placeholder="https://linkedin.com/in/..."></div>
        <div><label class="lbl">ქალაქი ${ai('city')}</label><input class="input" name="city" value="${v('city')}" placeholder="თბილისი ან დისტანციურად" required></div>
        <div><label class="lbl">ენები ${ai('languages')}</label><input class="input" name="languages" value="${v('languages')}" placeholder="ქართული, ინგლისური" required></div></div>
      <label class="lbl">ვის ეძებ?</label>${miss('looking_for')}<select class="input" name="looking_for" required><option value="">აირჩიე...</option>${META.roles.map((r) => `<option value="${r}" ${P0.looking_for === r ? 'selected' : ''}>${r}</option>`).join('')}</select>
      <label class="lbl">მიზანი</label>${miss('goal')}${choices('goal', META.goals, P0.goal)}
      <label class="lbl">საათები კვირაში</label>${miss('hours')}${choices('hours', META.hours, P0.hours)}
      <label class="lbl">რას ეძებ პლატფორმაზე?</label>${choices('side', ['ვეძებ გუნდს', 'მინდა გუნდში ჩართვა', 'ორივე'], P0.side)}
      <label class="lbl">იდეა ან ინტერესის სფერო (არასავალდებულო)</label><input class="input" name="idea" value="${esc(P0.idea || '')}" placeholder="მაგ. EdTech აპი სტუდენტებისთვის">
      <div class="err" id="err"></div>
      <div class="row" style="margin-top:20px"><button type="button" class="btn ghost" id="back">უკან</button><button class="btn" id="save">შენახვა და გაგრძელება</button></div>
    </form></div>`;
  $$('[data-group]').forEach((g) => g.addEventListener('click', (e) => {
    const b = e.target.closest('.choice'); if (!b) return;
    $$('.choice', g).forEach((x) => x.classList.toggle('on', x === b));
    g.nextElementSibling.value = b.dataset.v;
  }));
  $('#back').onclick = () => { draftState = null; onboarding(); };
  $('#pf').onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    for (const k of ['goal', 'hours']) if (!fd[k]) { $('#err').textContent = 'აირჩიე მიზანი და საათები.'; return; }
    $('#save').disabled = true;
    try {
      await api('/profile', { method: 'POST', body: fd });
      ME = await api('/me'); draftState = null;
      app.innerHTML = `<div class="onb center">${stepper(3)}<div style="color:var(--green)">${I('checkc').replace('class="i ', 'style="width:64px;height:64px" class="i ')}</div>
        <h1>პროფილი მზადაა</h1><p class="muted">ახლა შეგიძლია მოძებნო ადამიანები, ვისთანაც საცდელ პროექტზე იმუშავებ.</p>
        <div class="row" style="justify-content:center;margin-top:20px"><a class="btn" href="#/search">ადამიანების ძებნა</a><a class="btn ghost" href="#/home">მთავარზე გადასვლა</a></div></div>`;
    } catch (err) { $('#err').textContent = err.message; $('#save').disabled = false; }
  };
}

// ------------------------------------------------------------------ home (new design)
async function home() {
  app.innerHTML = shell('<p class="muted"><span class="spinner"></span> იტვირთება...</p>', 'home');
  const [projs, matches] = await Promise.all([api('/projects'), api('/matches')]);
  const name = ME.profile.name.split(' ')[0];
  const incoming = matches.filter((m) => m.incoming && m.status === 'pending');
  const waitingProp = matches.filter((m) => m.proposal_status === 'proposed');
  const active = projs.filter((p) => p.phase !== 'finished');
  const finished = projs.filter((p) => p.phase === 'finished');
  const next = [];
  if (incoming.length) next.push(['handshake', L(`${incoming.length} ახალი მოწვევა`, `${incoming.length} new invite(s)`), 'უპასუხე, რომ ჩატი გაიხსნას.', `#/chat/${incoming[0].id}`, 'ნახვა']);
  if (waitingProp.length) next.push(['sparkle', 'საცდელი პროექტი დასადასტურებელია', L(`${waitingProp[0].other}-თან ერთად`, `with ${waitingProp[0].other}`), `#/chat/${waitingProp[0].id}`, 'გახსნა']);
  for (const p of finished) next.push(['star', L(`რივიუ: ${p.name}`, `Review: ${p.name}`), 'შეაფასე გუნდელი ანონიმურად', `#/project/${p.id}`, 'შევსება']);
  if (!projs.length && !matches.length) next.push(['search', 'იპოვე პირველი გუნდელი', 'გაფილტრე როლით, უნარებით და საათებით', '#/search', 'ძებნა']);
  for (const p of active.slice(0, 1)) next.push(['board', L(`გააგრძელე: ${p.name}`, `Continue: ${p.name}`), `${p.done}/${p.total} დავალება შესრულებულია`, `#/project/${p.id}`, 'პროექტი']);
  const b = incoming.length ? { chat: incoming.length } : {};
  app.innerHTML = shell(`
    <div class="page-title"><div><h1>გამარჯობა, <span data-nt>${esc(name)}</span></h1><p class="muted" style="margin:0">აქ ჩანს, რა გელოდება დღეს.</p></div>
      <a class="btn" href="#/search">${I('search')} ადამიანების ძებნა</a></div>
    <div class="grid" style="grid-template-columns:2fr 1fr;align-items:start">
      <div class="grid">
        <div class="card"><h2>შემდეგი ნაბიჯი</h2>${next.length ? next.slice(0, 4).map(([ic, t, d, href, btn]) => `
          <div class="row" style="padding:12px 0;border-top:1px solid var(--line)"><span class="avatar brick">${I(ic)}</span><div style="flex:1"><b>${esc(t)}</b><div class="muted small">${esc(d)}</div></div><a class="btn sm ghost" href="${href}">${btn}</a></div>`).join('') : '<p class="muted">ახლა არაფერი გელოდება.</p>'}</div>
        <div class="card"><div class="row space"><h2 style="margin:0">ჩემი პროექტები</h2><a href="#/projects">ყველა →</a></div>
          ${projs.length ? projs.slice(0, 3).map(projRow).join('') : '<p class="muted" style="margin-top:10px">ჯერ პროექტი არ გაქვს. საცდელი პროექტი იწყება ჩატიდან, როცა ორივე მხარე თანახმაა.</p>'}</div>
      </div>
      <div class="grid">
        <div class="card"><div class="row"><span class="avatar">${initials(ME.profile.name)}</span><div><b>${esc(ME.profile.name)}</b><div class="muted small">${esc(ME.profile.role)}</div></div></div>
          <p class="small muted" style="margin-top:12px">${esc(ME.profile.side || '')} ${ME.profile.idea ? '· ' + esc(ME.profile.idea) : ''}</p><a class="btn sm ghost block" href="#/profile">პროფილის ნახვა</a></div>
        <div class="card"><h3>ჩატები</h3>${matches.length ? matches.slice(0, 4).map((m) => `<a class="row" style="padding:8px 0;color:var(--ink)" href="#/chat/${m.id}"><span class="avatar sm">${initials(m.other)}</span><span style="flex:1">${esc(m.other)}</span>${statusPill(m)}</a>`).join('') : '<p class="muted small">ჯერ ჩატი არ გაქვს.</p>'}</div>
        <div class="card"><h3>როგორ მუშაობს</h3><ol class="small muted" style="padding-left:18px;margin:0"><li>იპოვე და მოიწვიე</li><li>ჩატში შეთანხმდით</li><li>AI ადგენს საცდელ პროექტს</li><li>იმუშავეთ 1–14 დღე</li><li>ანონიმური რივიუ და გადაწყვეტილება</li></ol></div>
      </div></div>`, 'home', b);
}
const statusPill = (m) => (m.status === 'pending' ? `<span class="pill outline-brick">${m.incoming ? 'გიწვევს' : 'მოლოდინში'}</span>` : m.status === 'declined' ? '<span class="pill">უარყოფილი</span>' : m.proposal_status === 'started' ? '<span class="pill green">პროექტი</span>' : '');
function projRow(p) {
  const pct = p.total ? Math.round(100 * p.done / p.total) : 0;
  const phase = { upcoming: `იწყება ${fmtDate(p.start_date)}`, active: `${Math.max(0, daysBetween(todayISO(), p.end_date) + 1)} დღე დარჩა`, finished: 'დასრულდა' }[p.phase];
  return `<a class="card" style="display:block;margin-top:12px;box-shadow:none;color:var(--ink)" href="#/project/${p.id}"><div class="row space"><b>${esc(p.name)}</b><span class="pill">${phase}</span></div>
    <p class="muted small" style="margin:6px 0">${esc(p.goal)}</p><div class="row"><div class="progress" style="flex:1"><i style="width:${pct}%"></i></div><span class="small muted">${p.done}/${p.total}</span></div></a>`;
}

// ------------------------------------------------------------------ search
async function search() {
  const b = await badges();
  app.innerHTML = shell(`<h1>იპოვე, ვისთანაც ააშენებ</h1>
    <input class="input" id="q" placeholder="მოძებნე უნარით ან სახელით, მაგ. Figma, Python" style="font-size:1.05rem;padding:14px 18px">
    <div class="filters">
      <select class="input" id="f-side"><option value="">მხარე: ყველა</option><option value="ვეძებ გუნდს">ვეძებ გუნდს</option><option value="მინდა გუნდში ჩართვა">მინდა გუნდში ჩართვა</option><option value="ორივე">ორივე</option></select>
      <select class="input" id="f-role"><option value="">როლი: ყველა</option>${META.roles.map((r) => `<option value="${r}">${r}</option>`).join('')}</select>
      <select class="input" id="f-hours"><option value="">საათები: ყველა</option>${META.hours.map((r) => `<option value="${r}">${r}</option>`).join('')}</select>
      <input class="input" id="f-city" placeholder="ქალაქი" style="width:140px">
      <input class="input" id="f-lang" placeholder="ენა" style="width:120px">
      <label class="row small"><button class="toggle" id="f-done" type="button"></button> დასრულებული საცდელი პროექტით</label>
    </div><p class="muted small" id="count"></p><div class="person-grid" id="res"></div>`, 'search', b);
  let t;
  const load = async () => {
    const qs = new URLSearchParams({ q: $('#q').value, side: $('#f-side').value, role: $('#f-role').value, hours: $('#f-hours').value,
      city: $('#f-city').value, language: $('#f-lang').value, completed: $('#f-done').classList.contains('on') });
    const people = await api('/people?' + qs);
    $('#count').textContent = `${people.length} ადამიანი`;
    $('#res').innerHTML = people.length ? people.map((p) => `<div class="card person"><div class="row"><span class="avatar">${initials(p.name)}</span><div style="flex:1"><h3>${esc(p.name)}</h3><div class="muted small">${esc(p.role)}</div></div>
        ${p.trials_completed ? `<span class="pill brick">${I('check')} ${p.trials_completed} საცდელი</span>` : ''}</div>
        ${p.side ? `<span class="pill outline-brick" style="margin-top:12px">${esc(p.side)}</span>` : ''}
        ${p.idea ? `<p style="margin:10px 0 6px"><b>${esc(p.idea)}</b></p>` : ''}
        <div class="chips" style="margin:10px 0">${p.skills.split(',').filter(Boolean).slice(0, 4).map((s) => `<span class="pill">${esc(s.trim())}</span>`).join('')}</div>
        <p class="muted small">${I('pin')} <span data-nt>${esc(p.city)}</span> · ${esc(p.hours)} სთ/კვირა</p>
        <div class="row" style="margin-top:12px"><a class="btn ghost" style="flex:1" href="#/profile/${encodeURIComponent(p.name)}">პროფილი</a><button class="btn" style="flex:1" data-invite="${esc(p.name)}">მოწვევა</button></div></div>`).join('')
      : '<div class="card"><p class="muted">ამ ფილტრებით ვერავინ ვიპოვე. სცადე ნაკლები ფილტრი.</p></div>';
  };
  $('#q').oninput = () => { clearTimeout(t); t = setTimeout(load, 300); };
  $$('.filters select, .filters input').forEach((el) => { el.onchange = load; });
  $('#f-done').onclick = (e) => { e.currentTarget.classList.toggle('on'); load(); };
  $('#res').onclick = (e) => { const b2 = e.target.closest('[data-invite]'); if (b2) inviteModal(b2.dataset.invite); };
  load();
}
function inviteModal(name) {
  modal(`<h2>მოწვევა: ${esc(name)}</h2><p class="muted">${L(`ჩატი გაიხსნება, როცა ${esc(name)} მოწვევას მიიღებს.`, `The chat opens when ${esc(name)} accepts the invite.`)}</p>
    <textarea class="input" id="inv" placeholder="მოკლედ მოუყევი, რატომ გინდა ერთად მუშაობა...">${L('გამარჯობა! შენი პროფილი ვნახე და საცდელ პროექტზე ერთად მუშაობა მინდა.', 'Hi! I saw your profile and would like to work together on a trial project.')}</textarea>
    <div class="err" id="err"></div><div class="row" style="margin-top:12px"><button class="btn" id="send">გაგზავნა</button><button class="btn ghost" data-close>გაუქმება</button></div>`);
  $('#send').onclick = async () => {
    try { const r = await api('/invite', { method: 'POST', body: { to_name: name, text: $('#inv').value } }); closeModal(); go('#/chat/' + r.match_id); }
    catch (e) { $('#err').textContent = e.message; }
  };
}
function modal(html) {
  closeModal();
  const bg = document.createElement('div'); bg.className = 'modal-bg'; bg.id = 'modal';
  bg.innerHTML = `<div class="modal"><button class="close" data-close>${I('x')}</button>${html}</div>`;
  bg.addEventListener('click', (e) => { if (e.target === bg || e.target.closest('[data-close]')) closeModal(); });
  document.body.appendChild(bg);
}
const closeModal = () => $('#modal')?.remove();

// ------------------------------------------------------------------ chat + trial project (Task Designer)
let chatTimer = null;
async function chat(matchId) {
  clearInterval(chatTimer);
  const matches = await api('/matches');
  const b = { chat: matches.filter((m) => m.incoming && m.status === 'pending').length || undefined };
  if (!matchId && matches.length) matchId = matches[0].id;
  const cur = matches.find((m) => m.id === matchId);
  const list = matches.map((m) => `<a class="item ${m.id === matchId ? 'on' : ''}" href="#/chat/${m.id}" style="color:var(--ink);text-decoration:none"><span class="avatar">${initials(m.other)}</span>
    <div style="flex:1;min-width:0"><div class="row space"><span class="t">${esc(m.other)}</span><span class="small muted">${m.last ? esc(m.last.created_at.slice(11, 16)) : ''}</span></div>
    <div class="small muted">${esc(m.other_role)}</div><div class="s">${m.last ? esc(m.last.text) : 'ახალი საუბარი'}</div>${statusPill(m)}</div></a>`).join('');
  if (!cur) {
    app.innerHTML = shell(`<div class="chat"><div class="list"><div style="padding:14px"><h2>ჩატი</h2></div>${list || '<p class="muted" style="padding:14px">ჯერ საუბარი არ გაქვს. <a href="#/search">მოძებნე ადამიანები</a> და გაუგზავნე მოწვევა.</p>'}</div>
      <div class="conv" style="align-items:center;justify-content:center"><p class="muted">აირჩიე საუბარი</p></div><div class="info"></div></div>`, 'chat', b);
    return;
  }
  const other = await api('/profile/' + encodeURIComponent(cur.other)).catch(() => null);
  const prop = cur.status === 'accepted' ? await api(`/matches/${cur.id}/proposal`) : null;
  const headAction = cur.status === 'pending' && cur.incoming ? `<button class="btn sm" id="accept">მიღება</button><button class="btn sm ghost" id="decline">უარი</button>`
    : cur.status === 'accepted' ? (prop?.status === 'started' ? '<a class="btn sm" href="#/projects">პროექტზე გადასვლა</a>' : `<button class="btn sm" id="trial">${prop ? 'საცდელი პროექტის ნახვა' : 'საცდელი პროექტის დაწყება'}</button>`) : '';
  const banner = cur.status === 'pending' ? (cur.incoming ? L(`${esc(cur.other)} გიწვევს. მიიღე, რომ ჩატი გაიხსნას.`, `${esc(cur.other)} invited you. Accept to open the chat.`) : L(`მოწვევა გაგზავნილია. ჩატი გაიხსნება, როცა ${esc(cur.other)} მიიღებს.`, `Invite sent. The chat opens when ${esc(cur.other)} accepts.`))
    : cur.status === 'declined' ? 'მოწვევა უარყოფილია.' : prop?.status === 'proposed' ? 'საცდელი პროექტი ელოდება დადასტურებას.' : prop?.status === 'started' ? 'საცდელი პროექტი დაწყებულია.' : 'თანხმობა მიღებულია. შეთანხმდით და დაიწყეთ საცდელი პროექტი.';
  const op = other?.profile || {};
  app.innerHTML = shell(`<div class="chat"><div class="list"><div style="padding:14px"><h2 style="margin:0">ჩატი</h2></div><div style="overflow-y:auto">${list}</div></div>
    <div class="conv"><div class="head"><span class="avatar">${initials(cur.other)}</span><div style="flex:1"><b>${esc(cur.other)}</b><div class="small muted">${esc(cur.other_role)}</div></div>${headAction}</div>
      <div class="banner" style="margin:10px;border-radius:10px">${I('shield')}<span class="small">${banner}</span></div>
      <div class="msgs" id="msgs"></div>
      <form class="composer" id="cf"><input class="input" id="mt" placeholder="დაწერე შეტყობინება..." ${cur.status === 'accepted' || (!cur.incoming && cur.status === 'pending') ? '' : 'disabled'}><button class="btn">${I('send')}</button></form></div>
    <div class="info card" style="align-items:center;text-align:center;padding:20px"><span class="avatar lg">${initials(cur.other)}</span><h3 style="margin-top:10px">${esc(cur.other)}</h3>
      <div class="muted small">${esc(op.role || '')}</div>${op.side ? `<span class="pill outline-brick" style="margin:8px 0">${esc(op.side)}</span>` : ''}
      <div class="chips" style="justify-content:center;margin:10px 0">${String(op.skills || '').split(',').filter(Boolean).slice(0, 4).map((s) => `<span class="pill">${esc(s.trim())}</span>`).join('')}</div>
      <p class="small muted" style="text-align:left;width:100%">${I('pin')} <span data-nt>${esc(op.city || '')}</span><br>${I('clock')} ${esc(op.hours || '')} სთ/კვირა<br>${I('globe')} ${esc(op.languages || '')}</p>
      <p class="small" style="text-align:left;width:100%">${I('checkc')} ${op.trials_completed || 0} საცდელი პროექტი</p>
      <a href="#/profile/${encodeURIComponent(cur.other)}">სრული პროფილი →</a></div></div>`, 'chat', b);
  const drawMsgs = async () => {
    const msgs = await api(`/matches/${cur.id}/messages`);
    const box = $('#msgs'); if (!box) return clearInterval(chatTimer);
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    box.innerHTML = msgs.map((m) => `<div data-nt class="bubble ${m.author === ME.profile.name ? 'me' : ''}">${esc(m.text)}<div class="tm">${esc(m.created_at.slice(11, 16))}</div></div>`).join('') || '<p class="muted center small">ჯერ შეტყობინება არ არის.</p>';
    if (atBottom) box.scrollTop = box.scrollHeight;
  };
  await drawMsgs(); $('#msgs').scrollTop = 1e6;
  chatTimer = setInterval(drawMsgs, 8000);
  $('#cf').onsubmit = async (e) => { e.preventDefault(); const t = $('#mt').value.trim(); if (!t) return; $('#mt').value = ''; await api(`/matches/${cur.id}/messages`, { method: 'POST', body: { text: t } }); drawMsgs(); };
  $('#accept') && ($('#accept').onclick = async () => { await api(`/matches/${cur.id}/accept`, { method: 'POST' }); chat(cur.id); });
  $('#decline') && ($('#decline').onclick = async () => { await api(`/matches/${cur.id}/decline`, { method: 'POST' }); chat(cur.id); });
  $('#trial') && ($('#trial').onclick = () => trialModal(cur, prop));
}

function trialModal(match, prop) {
  if (!prop) {
    modal(`<div class="row" style="color:var(--brick)">${I('sparkle')}<span>AI შეადგენს თქვენი უნარების მიხედვით</span></div><h1 style="margin-top:8px">საცდელი პროექტი</h1>
      <p class="muted">პროექტი თქვენს რეალურ იდეას არ ეხება. მისი მიზანია, ნახოთ, როგორ მუშაობთ ერთად.</p>
      <label class="lbl">სფერო (არასავალდებულო)</label><select class="input" id="area"><option value="">ნებისმიერი</option><option>EdTech</option><option>FinTech</option><option value="მარკეტინგი">მარკეტინგი</option><option value="ბრენდინგი">ბრენდინგი</option><option value="ბიზნესი">ბიზნესი</option></select>
      <div class="grid" style="grid-template-columns:1fr 1fr"><div><label class="lbl">ხანგრძლივობა (დღე)</label><select class="input" id="days">${[7, 10, 14].map((d) => `<option ${d === 14 ? 'selected' : ''}>${d}</option>`).join('')}</select></div>
        <div><label class="lbl">დაწყება</label><input class="input" type="date" id="start" value="${new Date(Date.now() + 864e5).toISOString().slice(0, 10)}"></div></div>
      <div class="err" id="err"></div><button class="btn block" id="gen" style="margin-top:16px">${I('sparkle')} პროექტის შედგენა</button>`);
    $('#gen').onclick = () => generate(match, { area: $('#area').value, days: +$('#days').value, start_date: $('#start').value });
    return;
  }
  const pl = prop.plan;
  const meDone = prop.confirmed_by.includes(ME.profile.name);
  const otherDone = prop.confirmed_by.includes(match.other);
  modal(`<div class="row" style="color:var(--brick)">${I('sparkle')}<span>AI-მ შეადგინა თქვენი უნარების მიხედვით</span></div>
    <h1 style="margin-top:8px">თქვენი საცდელი პროექტი</h1>
    <div class="row space"><h2 style="margin:0">${esc(pl.name)}</h2><span class="pill">${I('cal')} ${pl.days} დღე · ${fmtDate(pl.start_date)} – ${fmtDate(pl.end_date)}</span></div>
    <div class="kv"><b>მიზანი</b><span>${esc(pl.goal)}</span></div>
    <div class="kv"><b>მონაწილეები</b><div class="row wrap">${pl.members.map((m) => `<span class="row"><span class="avatar sm">${initials(m)}</span>${esc(m)}</span>`).join('')}</div></div>
    <div class="kv"><b>როლები</b><div>${Object.entries(pl.roles || {}).map(([k, v]) => `<div><b>${esc(k)}</b>: ${esc(v)}</div>`).join('')}</div></div>
    <div class="kv"><b>ეტაპები</b><div class="timeline">${(pl.milestones || []).map((x) => `<div>${esc(x)}</div>`).join('')}</div></div>
    <div class="kv"><b>დავალებები</b><div>${pl.tasks.map((t) => `<div class="small" style="padding:3px 0"><b>${esc(t.owner)}</b> · ${esc(t.title)} <span class="muted">(${fmtDate(t.due_date)})</span></div>`).join('')}</div></div>
    ${Object.keys(pl.holidays || {}).length ? `<p class="small muted">${I('cal')} უქმე დღეები გათვალისწინებულია: ${Object.values(pl.holidays).map(esc).join(', ')}</p>` : ''}
    <div class="banner info" style="margin:14px 0">${I('help')}<span>სადღაც შუა გზაზე პირობები შეიცვლება. ეს საცდელი პროექტის ნაწილია.</span></div>
    <div class="row" style="margin:10px 0">${otherDone ? `<span class="avatar sm">${initials(match.other)}</span> ${L(`${esc(match.other)} დაადასტურა ✓`, `${esc(match.other)} confirmed ✓`)}` : L(`${esc(match.other)} ჯერ არ დაუდასტურებია`, `${esc(match.other)} hasn't confirmed yet`)}
      · <span style="color:var(--brick)">${meDone ? 'შენ დაადასტურე' : 'შენ გელოდება'}</span></div>
    <div class="err" id="err"></div>
    <div class="row"><button class="btn ghost" style="flex:1" id="regen">სხვა ვერსიის შედგენა</button><button class="btn" style="flex:1" id="confirm" ${meDone ? 'disabled' : ''}>${meDone ? 'დადასტურებულია' : 'დადასტურება და დაწყება'}</button></div>
    <p class="small muted center" style="margin-top:8px">პროექტი დაფაზე მხოლოდ მაშინ გამოჩნდება, როცა ორივე დაადასტურებს.</p>`);
  $('#regen').onclick = () => generate(match, { area: '', days: pl.days, start_date: pl.start_date });
  $('#confirm').onclick = async () => {
    try {
      const r = await api(`/matches/${match.id}/proposal/confirm`, { method: 'POST' });
      closeModal();
      if (r.started) { toast('პროექტი დაიწყო'); go('#/project/' + r.sprint_id); } else { toast('დადასტურდა. ველოდებით მეორე მხარეს.'); chat(match.id); }
    } catch (e) { $('#err').textContent = e.message; }
  };
}
async function generate(match, body) {
  const err = $('#err'); err.innerHTML = '<span class="spinner"></span> AI ადგენს პროექტს (≈20–40 წამი)...';
  $$('.modal button').forEach((b) => { b.disabled = true; });
  try { const p = await api(`/matches/${match.id}/proposal`, { method: 'POST', body }); trialModal(match, p); }
  catch (e) { err.textContent = e.message; $$('.modal button').forEach((b) => { b.disabled = false; }); }
}

// ------------------------------------------------------------------ projects list
async function projects() {
  const [list, b] = await Promise.all([api('/projects'), badges()]);
  const label = { upcoming: 'მალე იწყება', active: 'მიმდინარე', finished: 'დასრულებული' };
  app.innerHTML = shell(`<div class="page-title"><div><h1>ყველა პროექტი</h1><p class="muted" style="margin:0">შენი საცდელი პროექტები</p></div></div>
    ${list.length ? `<div class="proj-list">${list.map((p) => {
      const pct = p.total ? Math.round(100 * p.done / p.total) : 0;
      return `<div class="card" data-go="#/project/${p.id}"><div class="row space"><span class="pill ${p.phase === 'active' ? 'green' : p.phase === 'finished' ? '' : 'outline-brick'}">${label[p.phase]}</span><span class="small muted">${fmtDate(p.start_date)} – ${fmtDate(p.end_date)}</span></div>
        <h2 style="margin:12px 0 6px">${esc(p.name)}</h2><p class="muted">${esc(p.goal)}</p>
        <div class="row" style="margin:10px 0">${p.members.map((m) => `<span class="row small"><span class="avatar sm">${initials(m.name)}</span>${esc(m.name)}</span>`).join('')}</div>
        <div class="row"><div class="progress" style="flex:1"><i style="width:${pct}%"></i></div><span class="small muted">${p.done}/${p.total}</span></div></div>`;
    }).join('')}</div>` : `<div class="card center" style="padding:40px"><h2>ჯერ პროექტი არ გაქვს</h2><p class="muted">საცდელი პროექტი იწყება ჩატიდან, როცა ორივე მხარე დაადასტურებს AI-ის შედგენილ გეგმას.</p><a class="btn" href="#/search">ადამიანების ძებნა</a></div>`}`, 'projects', b);
  $$('[data-go]').forEach((el) => { el.onclick = () => go(el.dataset.go); });
}

// ------------------------------------------------------------------ project board + AI bubble
let PROJECT = null;
async function project(id) {
  const [p, b] = await Promise.all([api('/projects/' + id), badges()]);
  PROJECT = p;
  const me = ME.profile.name;
  const today = todayISO();
  const cols = [['todo', 'To do'], ['in_progress', 'In progress'], ['done', 'Done']];
  const done = p.tasks.filter((t) => t.status === 'done').length;
  const pct = p.tasks.length ? Math.round(100 * done / p.tasks.length) : 0;
  const daysInfo = p.phase === 'upcoming' ? `იწყება ${fmtDate(p.start_date)}` : p.phase === 'active' ? `${daysBetween(today, p.end_date) + 1} დღე დარჩა` : 'დასრულდა';
  const reviewBox = p.phase === 'finished' ? `<div class="banner info" style="margin-bottom:14px">${I('star')}<div style="flex:1">${p.review.to_review.length
    ? `<b>პროექტი დასრულდა.</b> შეაფასე: ${p.review.to_review.map((n) => `<a href="#/review/${p.id}/${encodeURIComponent(n)}">${esc(n)}</a>`).join(', ')}`
    : p.decision?.ready ? '<b>რივიუები გაიხსნა.</b>' : `<b>რივიუ გაგზავნილია.</b> <span class="muted">${esc(p.review.status)}</span>`}</div>
    ${p.decision?.ready ? `<a class="btn sm" href="#/decision/${p.id}">შედეგის ნახვა</a>` : ''}</div>` : '';
  app.innerHTML = shell(`
    <div class="row space wrap" style="margin-bottom:12px"><div><h1 style="margin:0">${esc(p.name)}</h1>
      <div class="row wrap muted small" style="margin-top:6px">${p.members.map((m) => `<span class="row" style="gap:4px"><span class="avatar sm">${initials(m.name)}</span>${esc(m.name)}</span>`).join('')}
        <span>${I('cal')} ${daysInfo}</span><div class="progress" style="width:200px"><i style="width:${pct}%"></i></div><span>${done} / ${p.tasks.length} შესრულებული</span></div></div>
      <a class="btn ghost sm" href="#/projects">← ყველა პროექტი</a></div>
    <p class="muted" style="margin:0 0 12px">${I('arrow')} ${esc(p.goal)}</p>
    ${p.stress_active && p.phase !== 'finished' ? `<div class="banner dark" style="margin-bottom:14px">${I('alert')}<span><b>პირობა შეიცვალა:</b> ${esc(p.stress_moment)}</span></div>` : p.phase !== 'finished' ? `<p class="small muted">${I('alert')} სტრეს-მომენტი: ${fmtDate(p.stress_date)}</p>` : ''}
    ${reviewBox}
    <div class="board">${cols.map(([k, l]) => {
      const items = p.tasks.filter((t) => t.status === k);
      return `<div class="col" data-col="${k}"><h3>${l} · ${items.length}</h3>${items.map((t) => {
        const late = k !== 'done' && t.due_date.slice(0, 10) < today;
        return `<div class="task ${t.owner === me ? 'mine' : ''} ${late ? 'late' : ''}" draggable="${t.owner === me && p.phase !== 'finished'}" data-id="${t.id}">
          <div class="row space" style="align-items:start"><b>${esc(t.title)}</b>${k === 'done' ? `<span class="submitted">${I('check')} ჩაბარდა</span>` : ''}</div>
          ${t.instruction ? `<div class="ins">${esc(t.instruction)}</div>` : ''}
          <div class="meta"><span class="avatar sm">${initials(t.owner)}</span><span>${I('cal')} ${fmtDate(t.due_date)}</span>${late ? '<span style="color:var(--error)">ვადა გავიდა</span>' : ''}</div></div>`;
      }).join('')}</div>`;
    }).join('')}</div>
    <p class="small muted" style="margin-top:10px">ბარათს მხოლოდ მისი პასუხისმგებელი გადაათრევს (შენი ბარათები მწვანე ხაზითაა მონიშნული).</p>`, 'projects', b);
  // drag & drop
  $$('.task[draggable="true"]').forEach((el) => {
    el.ondragstart = (e) => { e.dataTransfer.setData('text/plain', el.dataset.id); el.classList.add('dragging'); };
    el.ondragend = () => el.classList.remove('dragging');
  });
  $$('.col').forEach((col) => {
    col.ondragover = (e) => { e.preventDefault(); col.classList.add('over'); };
    col.ondragleave = () => col.classList.remove('over');
    col.ondrop = async (e) => {
      e.preventDefault(); col.classList.remove('over');
      const tid = e.dataTransfer.getData('text/plain');
      try { await api('/tasks/' + tid, { method: 'PATCH', body: { status: col.dataset.col } }); project(id); }
      catch (err) { toast(err.message); }
    };
  });
  mountAI(p);
}

const AI = { open: false, agent: 'assistant', threads: {}, log: { assistant: [], designer: [] }, pending: {} };
function closeAI() { $('#fab')?.remove(); $('#aip')?.remove(); AI.open = false; }
function mountAI(p) {
  closeAI();
  const fab = document.createElement('button'); fab.className = 'fab'; fab.id = 'fab'; fab.title = 'AI ასისტენტი'; fab.innerHTML = I('sparkle');
  fab.onclick = () => { AI.open = !AI.open; drawAI(p); };
  document.body.appendChild(fab);
  if (AI.sprint !== p.id) { AI.sprint = p.id; AI.threads = {}; AI.log = { assistant: [], designer: [] }; AI.pending = {}; }
}
const QUICK = {
  assistant: ['რა დაგვრჩა?', 'დაგვილაგე პრიორიტეტები', 'ვის რა ვადა აქვს?', 'ვის სჭირდება შეხსენება?'],
  designer: ['მაჩვენე გეგმა', 'ჩემს დავალებას ვადა 1 დღით გადაუწიე', 'დავალების ინსტრუქცია შევცვალოთ', 'სხვა იდეა გვინდა'],
};
function drawAI(p) {
  $('#aip')?.remove();
  if (!AI.open) return;
  const a = AI.agent;
  const panel = document.createElement('div'); panel.className = 'ai-panel'; panel.id = 'aip';
  const pend = AI.pending[a];
  panel.innerHTML = `<div class="head"><div class="row space"><b>${I('sparkle')} AI ${a === 'assistant' ? 'ასისტენტი' : 'დავალების დიზაინერი'}</b><button class="btn sm ghost" style="color:var(--paper);border-color:transparent;padding:2px" id="aix">${I('x')}</button></div>
      <div class="tabs"><button data-a="assistant" class="${a === 'assistant' ? 'on' : ''}">ასისტენტი</button><button data-a="designer" class="${a === 'designer' ? 'on' : ''}">გეგმის შეცვლა</button></div></div>
    <div class="msgs" id="aim">${AI.log[a].length ? '' : `<div class="ai-msg small muted">${a === 'assistant' ? 'მკითხე, რა დარჩა, ვის რა ვადა აქვს, ან მთხოვე შეხსენების გაგზავნა.' : 'შემიძლია შევცვალო ვადები, დავალებების დეტალები ან, ორივეს თანხმობით, მთელი იდეა.'}</div>`}
      ${AI.log[a].map(([who, t]) => `<div data-nt class="ai-msg ${who}">${who === 'me' ? esc(t) : md(t)}</div>`).join('')}
      ${pend ? `<div class="approve"><b>${I('alert')} ${esc(pend.question)}</b><pre>${esc(JSON.stringify(pend.details, null, 2))}</pre><div class="row"><button class="btn sm" id="yes">დადასტურება</button><button class="btn sm ghost" id="no">უარი</button></div></div>` : ''}</div>
    <div class="quick">${QUICK[a].map((q) => `<button>${esc(q)}</button>`).join('')}</div>
    <form class="composer" id="aif"><input class="input" id="ait" placeholder="დაწერე..." ${pend ? 'disabled' : ''}><button class="btn" ${pend ? 'disabled' : ''}>${I('send')}</button></form>`;
  document.body.appendChild(panel);
  const box = $('#aim'); box.scrollTop = box.scrollHeight;
  $('#aix').onclick = () => { AI.open = false; drawAI(p); };
  $$('.tabs button', panel).forEach((bt) => { bt.onclick = () => { AI.agent = bt.dataset.a; drawAI(p); }; });
  $$('.quick button', panel).forEach((bt) => { bt.onclick = () => !pend && sendAI(p, bt.textContent); });
  $('#aif').onsubmit = (e) => { e.preventDefault(); const t = $('#ait').value.trim(); if (t) sendAI(p, t); };
  if (pend) { $('#yes').onclick = () => sendAI(p, null, true); $('#no').onclick = () => sendAI(p, null, false); }
}
async function sendAI(p, text, approve) {
  const a = AI.agent;
  if (text) AI.log[a].push(['me', text]);
  AI.pending[a] = null;
  drawAI(p);
  $('#aim').insertAdjacentHTML('beforeend', '<div class="ai-msg small muted" id="thinking"><span class="spinner"></span> ფიქრობს...</div>');
  $('#aim').scrollTop = 1e6;
  try {
    const r = await api('/agent', { method: 'POST', body: { agent: a, sprint_id: p.id, thread: AI.threads[a] || '', message: text || '', approve: approve ?? null } });
    AI.threads[a] = r.thread;
    if (r.pending) AI.pending[a] = r.pending;
    else if (r.reply) AI.log[a].push(['', r.reply]);
    if (r.tools.some((t) => /update|replace|delete|publish/.test(t))) { const keep = AI.open; await project(p.id); AI.open = keep; }
  } catch (e) { AI.log[a].push(['err', e.message]); }
  drawAI(PROJECT || p);
}

// ------------------------------------------------------------------ review (Profile Analyst)
const QS = [['q1_delivery', 'შეასრულა, რაც დაპირდა?'], ['q2_deadlines', 'ვადებს იცავდა?'], ['q3_change', 'როგორ მოიქცა, როცა პირობა შეიცვალა ან ვადა შემცირდა?'],
  ['q4_conflict', 'როგორ მართავდა უთანხმოებას?'], ['q5_communication', 'რამდენად ჩართული იყო კომუნიკაციაში?'], ['q6_skills_fit', 'რამდენად შეავსო გუნდის უნარები?']];
async function reviewPage(sprintId, person) {
  const p = await api('/projects/' + sprintId);
  const other = (p.members.find((m) => m.name === person) || {});
  const closes = Math.max(0, daysBetween(todayISO(), p.end_date) + 3);
  const ans = {};
  app.innerHTML = shell(`<div class="review card">
    <p class="muted small">საცდელი პროექტი დასრულდა · <span data-nt>${esc(p.name)}</span></p><h1>${L(`როგორ იყო ${esc(person)}-თან მუშაობა?`, `How was working with ${esc(person)}?`)}</h1>
    <div class="row" style="margin:10px 0"><span class="avatar">${initials(person)}</span><b>${esc(person)}</b><span class="muted">· ${esc(other.role || '')}</span></div>
    <div class="banner">${I('lock')}<span>${L(`შენი პასუხები ანონიმურია. ${esc(person)} მათ ნახავს მხოლოდ მაშინ, როცა ყველა შეავსებს.`, `Your answers are anonymous. ${esc(person)} sees them only after everyone has submitted.`)}</span></div>
    <p class="muted small" style="margin:12px 0">${I('clock')} ${L(`რივიუ დაიხურება ${closes} დღეში`, `Review closes in ${closes} days`)}</p>
    ${QS.map(([k, q], i) => `<div class="qrow"><span>${i + 1}. ${q}</span><div class="scale" data-q="${k}"><span class="lab">საერთოდ</span>${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-v="${n}">${n}</button>`).join('')}${k === 'q4_conflict' ? '<button type="button" class="wide" data-v="none">უთანხმოება არ ყოფილა</button>' : '<span class="lab">სრულად</span>'}</div></div>`).join('')}
    <div class="qrow"><span>7. გააგრძელებდი ამ ადამიანთან მუშაობას?</span><div class="scale" data-q="q7_continue"><button type="button" class="wide" style="width:110px" data-v="yes">კი</button><button type="button" class="wide" style="width:110px" data-v="no">არა</button></div></div>
    <label class="lbl">8. რა იყო კარგი და რა შეიძლება უკეთესი ყოფილიყო? <span class="muted">(არასავალდებულო)</span></label>
    <textarea class="input" id="q8" maxlength="500" placeholder="გაგვიზიარე აზრი..."></textarea><p class="small muted" style="text-align:right" id="cnt">0 / 500</p>
    <div class="err" id="err"></div><button class="btn block" id="sub">რივიუს გაგზავნა</button>
    <p class="small muted center" style="margin-top:8px">გაგზავნის შემდეგ რივიუს შეცვლა შეუძლებელია.</p></div>`, 'projects');
  $$('.scale').forEach((s) => s.addEventListener('click', (e) => {
    const bt = e.target.closest('button'); if (!bt) return;
    $$('button', s).forEach((x) => x.classList.toggle('on', x === bt)); ans[s.dataset.q] = bt.dataset.v;
  }));
  $('#q8').oninput = (e) => { $('#cnt').textContent = `${e.target.value.length} / 500`; };
  $('#sub').onclick = async () => {
    const need = [...QS.map((q) => q[0]), 'q7_continue'].filter((k) => !ans[k]);
    if (need.length) { $('#err').textContent = L(`უპასუხე ყველა კითხვას (აკლია ${need.length}).`, `Answer all questions (${need.length} missing).`); return; }
    if (!confirm(tr('გაგზავნილი რივიუს შეცვლა შეუძლებელია. გავაგზავნო?'))) return;
    const body = { reviewee: person, q8_text: $('#q8').value };
    for (const [k] of QS) body[k] = k === 'q4_conflict' ? String(ans[k]) : +ans[k];
    body.q7_continue = ans.q7_continue;
    try { await api(`/projects/${sprintId}/review`, { method: 'POST', body }); toast('რივიუ გაიგზავნა'); go('#/project/' + sprintId); }
    catch (e) { $('#err').textContent = e.message; }
  };
}

// ------------------------------------------------------------------ decision
async function decisionPage(id) {
  const p = await api('/projects/' + id);
  const d = p.decision;
  if (!d?.ready) { app.innerHTML = shell(`<div class="decision card"><h2>შედეგი ჯერ დახურულია</h2><p class="muted">${esc(p.review.status)}</p><a class="btn" href="#/project/${id}">პროექტზე დაბრუნება</a></div>`, 'projects'); return; }
  const done = p.tasks.filter((t) => t.status === 'done').length;
  const days = daysBetween(p.start_date, p.end_date) + 1;
  const other = d.others[0];
  const match = (await api('/matches')).find((m) => m.other === other);
  app.innerHTML = shell(d.both_continue ? `<div class="decision"><div class="row" style="justify-content:center"><span class="avatar brick">${initials(ME.profile.name)}</span>${I('link')}<span class="avatar">${initials(other)}</span></div>
      <h1 style="margin-top:14px">ორივეს გინდათ გაგრძელება</h1><p class="muted">${L(`${esc(ME.profile.name)}-მა და ${esc(other)}-მა საცდელი პროექტი დაასრულეს და ორივემ „კი“ თქვა.`, `${esc(ME.profile.name)} and ${esc(other)} finished the trial project and both said “yes”.`)}</p>
      <div class="card"><div class="row space"><b>${esc(p.name)}</b><span class="pill outline-brick">${days} დღე</span></div><p class="muted" style="margin:8px 0 0">${done} / ${p.tasks.length} დავალება შესრულებულია</p></div>
      <div class="card"><h3>შემდეგი ნაბიჯები</h3>${[['users', 'შეთანხმდით როლებსა და პასუხისმგებლობებზე'], ['pencil', 'წილზე და საკუთრებაზე ადრევე, წერილობით შეთანხმდით'], ['cal', 'დაგეგმეთ პირველი თვე ერთად']].map(([i, t]) => `<div class="row" style="padding:10px 0;border-top:1px solid var(--line);color:var(--brick)">${I(i)}<span style="color:var(--ink)">${t}</span></div>`).join('')}
        <p class="small muted">რივიუები და თანამშრომლობის ისტორია უკვე თქვენს პროფილებზეა.</p></div>
      <div class="row" style="margin-top:18px">${match ? `<a class="btn" style="flex:1" href="#/chat/${match.id}">${L(`ჩატი ${esc(other)}-თან`, `Chat with ${esc(other)}`)}</a>` : ''}<a class="btn ghost" style="flex:1" href="#/profile">რივიუების ნახვა</a></div></div>`
    : `<div class="decision"><div class="center"><span class="avatar lg">${initials(other)}</span></div><h1 style="margin-top:14px">ამჯერად ერთად არ აგრძელებთ</h1>
      <p class="muted">საცდელი პროექტი სწორედ ამისთვისაა. ნახე, როგორ მუშაობ სხვებთან, და ეს გამოცდილება უკვე შენს პროფილზეა.</p>
      <div class="card"><b>${esc(p.name)}</b><div class="row space" style="margin-top:10px"><span>${days} დღე</span><span>${done} / ${p.tasks.length} შესრულებული</span></div><div class="progress" style="margin-top:8px"><i style="width:${p.tasks.length ? 100 * done / p.tasks.length : 0}%"></i></div></div>
      <div class="card"><h3>რა მიიღე</h3>${['თანამშრომლობის ისტორია განახლდა', 'პროექტი დაემატა შენს პროფილს', 'რივიუები ხელმისაწვდომია შენს პროფილზე'].map((t) => `<div class="row" style="padding:8px 0;border-top:1px solid var(--line)"><span style="color:var(--brick)">${I('checkc')}</span>${t}</div>`).join('')}</div>
      <div class="row" style="margin-top:18px"><a class="btn" style="flex:1" href="#/search">ახალი ადამიანების ძებნა</a><a class="btn ghost" style="flex:1" href="#/profile">ჩემი პროფილი</a></div></div>`, 'projects');
}

// ------------------------------------------------------------------ profile (new vertical layout)
async function profilePage(name) {
  const target = name || ME.profile.name;
  const [d, b] = await Promise.all([api('/profile/' + encodeURIComponent(target)), badges()]);
  const p = d.profile, m = d.metrics;
  const lvl = (v) => (v == null ? ['na', 'ჯერ მონაცემი არ არის'] : v >= 80 ? ['', 'ძლიერი'] : v >= 50 ? ['mid', 'საშუალო'] : ['mid', 'დასახვეწი']);
  const traits = [['ასრულებს დაპირებას', m.completion_rate_pct, `${m.tasks_done}/${m.tasks_taken} დავალება`], ['იცავს ვადებს', m.on_time_rate_pct, 'დასრულებული დავალებებიდან'],
    ['პირობის შეცვლისას', m.after_stress_on_time_pct, 'სტრეს-მომენტის შემდეგ']];
  app.innerHTML = shell(`<div class="prof">
    <div class="card prof-head"><span class="avatar lg">${initials(p.name)}</span>
      <div><h1 style="margin:0">${esc(p.name)}</h1><div class="muted">${esc(p.role)}${p.university ? ' · ' + esc(p.university) : ''}</div>
        <div class="row wrap" style="margin-top:10px">${p.side ? `<span class="pill brick">${esc(p.side)}</span>` : ''}${p.idea ? `<span class="pill">${esc(p.idea)}</span>` : ''}</div>
        <div class="row wrap muted small" style="margin-top:10px"><span>${I('pin')} <span data-nt>${esc(p.city)}</span></span><span>${I('clock')} ${esc(p.hours)} სთ/კვირა</span><span>${I('globe')} ${esc(p.languages)}</span>
          ${p.linkedin ? `<a href="${esc(p.linkedin)}" target="_blank" rel="noopener">${I('link')} LinkedIn</a>` : ''}</div></div>
      <div class="grid" style="gap:8px">${d.is_me ? '<a class="btn ghost" href="#/onboarding" id="edit">პროფილის რედაქტირება</a><button class="btn" id="share">ბმულის კოპირება</button>' : `<button class="btn" id="inv">მოწვევა</button>`}</div></div>
    <div class="card"><div class="chips">${p.skills.split(',').filter(Boolean).map((s) => `<span class="pill">${esc(s.trim())}</span>`).join('')}</div>${p.bio ? `<p style="margin:14px 0 0">${esc(p.bio)}</p>` : ''}</div>
    <div class="card"><div class="row space"><h2 style="margin:0">თანამშრომლობის სტატისტიკა</h2><span class="vis">${I('eye')} ყველასთვის</span></div>
      <div class="stats" style="margin-top:14px"><div class="stat"><b>${m.sprints_completed}</b><span class="small muted">დასრულებული საცდელი პროექტი</span></div>
        <div class="stat"><b>${m.tasks_done}/${m.tasks_taken}</b><span class="small muted">შესრულებული დავალება</span></div>
        <div class="stat"><b>${m.on_time_rate_pct ?? '—'}${m.on_time_rate_pct != null ? '%' : ''}</b><span class="small muted">დროზე</span></div>
        <div class="stat"><b>${m.continue_yes}/${m.reviews_received}</b><span class="small muted">გააგრძელებდა</span></div></div></div>
    <div class="card"><div class="row space"><h2 style="margin:0">როგორ ვმუშაობ</h2><span class="vis">${I('eye')} მხოლოდ დაფის მონაცემებით</span></div>
      ${m.full_analysis ? traits.map(([t, v, note]) => { const [c, l] = lvl(v); return `<div class="trait"><span>${t}</span><span class="lvl ${c}">${l}</span><span class="small muted">${note}</span></div>`; }).join('')
        : `<p class="muted" style="margin-top:10px">${I('lock')} ${esc(m.note || 'მონაცემი ჯერ ცოტაა.')}</p>`}</div>
    <div class="card"><div class="row space"><h2 style="margin:0">${I('sparkle')} AI შეჯამება</h2><span class="vis">${I('eye')} დამთხვევებისთვის</span></div>
      <div id="sum">${m.full_analysis ? '<button class="btn sm ghost" id="gensum" style="margin-top:10px">შეჯამების ნახვა</button>' : '<p class="muted" style="margin-top:10px">გამოჩნდება 2 დასრულებული პროექტის შემდეგ. AI წერს მხოლოდ ობიექტურ მაჩვენებლებზე დაყრდნობით.</p>'}</div></div>
    <div class="card"><div class="row space"><h2 style="margin:0">რივიუები</h2><span class="vis">${I('lock')} ანონიმური, ავტორის გარეშე</span></div>
      ${d.reviews.length ? d.reviews.map((r) => `<div style="padding:12px 0;border-top:1px solid var(--line)"><div class="row space"><span>${r.text ? `„${esc(r.text)}“` : '<span class="muted">ტექსტის გარეშე</span>'}</span><span class="pill ${r.continue === 'yes' ? 'green' : ''}">${r.continue === 'yes' ? 'გააგრძელებდა' : 'არ გააგრძელებდა'}</span></div>
        <div class="small muted">${esc(r.sprint)}</div>${r.comments.map((c) => `<div class="small" style="margin-top:6px;padding-left:12px;border-left:2px solid var(--line)">შენი პასუხი: ${esc(c)}</div>`).join('')}
        ${d.is_me && !r.comments.length ? `<button class="btn sm ghost" data-cmt="${r.id}" style="margin-top:6px">კომენტარის დამატება</button>` : ''}</div>`).join('')
        : '<p class="muted" style="margin-top:10px">ჯერ გახსნილი რივიუ არ არის. რივიუები ჩანს, როცა გუნდის ყველა წევრი შეავსებს.</p>'}</div>
    <div class="card"><h2>პროექტები</h2>${d.projects.length ? d.projects.map((x) => `<div class="row space" style="padding:10px 0;border-top:1px solid var(--line)"><b>${esc(x.name)}</b><span class="muted small">${esc(x.role)}</span><span class="muted small">${fmtDate(x.end_date)}</span>${d.is_me ? `<a href="#/project/${x.id}">ნახვა</a>` : ''}</div>`).join('') : '<p class="muted">ჯერ პროექტი არ არის.</p>'}</div>
  </div>`, name && !d.is_me ? 'search' : 'profile', b);
  $('#share') && ($('#share').onclick = () => { navigator.clipboard?.writeText(location.origin + '/#/profile/' + encodeURIComponent(p.name)); toast('ბმული დაკოპირდა'); });
  $('#inv') && ($('#inv').onclick = () => inviteModal(p.name));
  $('#edit') && ($('#edit').onclick = () => { draftState = { draft: { ...ME.profile, skills: ME.profile.skills.split(','), languages: ME.profile.languages.split(',') }, ai_fields: [] }; });
  $('#gensum') && ($('#gensum').onclick = async () => {
    $('#sum').innerHTML = '<p class="muted"><span class="spinner"></span> AI წერს...</p>';
    try { const s = await api(`/profile/${encodeURIComponent(p.name)}/summary`, { method: 'POST' }); $('#sum').innerHTML = `<p style="margin-top:10px">${esc(s.summary || s.note)}</p>`; }
    catch (e) { $('#sum').innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  });
  $$('[data-cmt]').forEach((bt) => { bt.onclick = () => {
    modal('<h2>კომენტარი რივიუზე</h2><p class="muted">რივიუ არ შეიცვლება. შენი პასუხი მის ქვეშ გამოჩნდება.</p><textarea class="input" id="ct" maxlength="500"></textarea><div class="err" id="err"></div><button class="btn" id="cs" style="margin-top:10px">დამატება</button>');
    $('#cs').onclick = async () => { try { await api('/reviews/comment', { method: 'POST', body: { review_id: bt.dataset.cmt, text: $('#ct').value } }); closeModal(); profilePage(name); } catch (e) { $('#err').textContent = e.message; } };
  }; });
}

// ------------------------------------------------------------------ settings, help, rules
async function settings() {
  const p = ME.profile || {};
  app.innerHTML = shell(`<h1>პარამეტრები</h1><p class="muted">ანგარიში, მხარე და კონფიდენციალურობა.</p>
    <div class="settings"><div class="card menu" style="padding:10px"><a class="on" href="#acc">${I('user')} ანგარიში</a><a href="#side">${I('users')} ჩემი მხარე</a><a href="#priv">${I('shield')} კონფიდენციალურობა</a></div>
    <div class="grid">
      <div class="card" id="acc"><h2>ანგარიში</h2><div class="kv"><span class="muted">სახელი</span><span>${esc(ME.name)}</span></div><div class="kv"><span class="muted">ელფოსტა</span><span>${esc(ME.email)}</span></div>
        <div class="kv" style="border:0"><span class="muted">პროფილი</span><a href="#/onboarding" id="editp">რედაქტირება</a></div></div>
      <div class="card" id="side"><h2>ჩემი მხარე</h2><p class="muted small">ეს ცვლის, ვინ გხედავს ძებნაში.</p><p><b>${esc(p.side || 'არ არის არჩეული')}</b></p><a class="btn sm ghost" href="#/onboarding" id="editp2">შეცვლა</a></div>
      <div class="card" id="priv"><h2>კონფიდენციალურობა</h2>
        <div class="row space" style="padding:8px 0"><span>რივიუს ავტორი არასოდეს ჩანს</span><span class="pill green">${I('lock')} ყოველთვის</span></div>
        <div class="row space" style="padding:8px 0"><span>რივიუები იხსნება მხოლოდ ყველას შევსების შემდეგ (ან 3 დღეში)</span><span class="pill green">${I('lock')} ყოველთვის</span></div>
        <div class="row space" style="padding:8px 0"><span>CV-ის ფაილი არ ინახება, მხოლოდ შენ მიერ დადასტურებული ველები</span><span class="pill green">${I('lock')} ყოველთვის</span></div></div>
      <div class="card" style="border-color:var(--error)"><h2 style="color:var(--error)">საშიში ზონა</h2><p class="muted small">ამ ვერსიაში ანგარიშის წაშლა ავტომატურად არ ხდება: მოგვწერე და პროფილსა და მონაცემებს ხელით წავშლით.</p><a class="btn danger sm" href="#/help">დახმარება</a></div>
    </div></div>`, 'settings');
  const prep = () => { draftState = { draft: { ...p, skills: String(p.skills || '').split(','), languages: String(p.languages || '').split(',') }, ai_fields: [] }; };
  $('#editp').onclick = prep; $('#editp2').onclick = prep;
}
const HELP_Q = [
  ['რა მოხდება, თუ გუნდელი საცდელი პროექტის დროს გაქრება?', 'ბარათები და ვადები დაფაზე ჩანს. AI ასისტენტი გეტყვის, რა აგვიანდება, და შეგიძლია შეხსენება გაუგზავნო. თუ ადამიანი არ ბრუნდება, პროექტის ბოლოს ეს რივიუში და მაჩვენებლებში აისახება.'],
  ['ვინ ხედავს ჩემს რივიუებს?', 'რივიუს ავტორი არავისთვის ჩანს. რივიუ იხსნება მხოლოდ მაშინ, როცა გუნდის ყველა წევრი შეავსებს ან 3 დღე გავა.'],
  ['AI ჩვენ ნაცვლად ასრულებს დავალებებს?', 'არა. AI ადგენს პროექტს, გეუბნება რა დარჩა და გეხმარება ვადების შეცვლაში. ის არ წერს შენი სახელით და დავალებას შენ ნაცვლად არ ასრულებს.'],
  ['ვის ეკუთვნის საცდელ პროექტში შექმნილი ნამუშევარი?', 'საცდელი პროექტი თქვენს რეალურ იდეას არ ეხება. შექმნილი მასალა თქვენ ორივეს ეკუთვნის; ამაზე წინასწარ შეთანხმდით.'],
  ['რამდენ ხანს გრძელდება საცდელი პროექტი?', '1-დან 14 დღემდე. ხანგრძლივობას პროექტის შედგენისას ირჩევთ.'],
  ['შემიძლია მოგვიანებით შევცვალო ჩემი მხარე?', 'კი. პროფილის რედაქტირებიდან ნებისმიერ დროს.'],
];
function helpPage() {
  const authed = !!ME;
  const body = `<div class="help-hero"><h1>რით დაგეხმაროთ?</h1><input class="input" id="hq" placeholder="მოძებნე პასუხი..."></div>
    <div class="grid" style="grid-template-columns:repeat(3,1fr);margin:18px 0">${[['rocket', 'დაწყება', 'CoFound Lab-ის საფუძვლები'], ['chat', 'მოწვევა და ჩატი', 'იპოვე და დაელაპარაკე გუნდელს'], ['folder', 'საცდელი პროექტი', 'დაბალი რისკის პროექტი ერთად'],
      ['star', 'რივიუ და პროფილი', 'შექმენი რეპუტაცია და ნდობა'], ['shield', 'უსაფრთხოება', 'დაცული იყავი პლატფორმაზე'], ['user', 'ანგარიში', 'მართე ანგარიში და პროფილი']]
      .map(([i, t, d]) => `<div class="card row" style="align-items:start">${I(i).replace('class="i ', 'style="width:32px;height:32px;color:var(--green)" class="i ')}<div><b>${t}</b><div class="muted small">${d}</div></div></div>`).join('')}</div>
    <h2>ხშირი კითხვები</h2><div class="card faq" id="hl">${HELP_Q.map(([q, a], i) => `<details ${i ? '' : 'open'}><summary>${q}</summary><p>${a}</p></details>`).join('')}</div>
    <h2 style="margin-top:20px">წესები</h2><div class="grid" style="grid-template-columns:1fr 1fr"><a class="card row space" href="#/rules" style="color:var(--ink)"><span>${I('file')} საზოგადოების წესები</span>${I('arrow')}</a><a class="card row space" href="#/rules" style="color:var(--ink)"><span>${I('lock')} კონფიდენციალურობის პოლიტიკა</span>${I('arrow')}</a></div>
    <div class="card row space" style="margin-top:18px"><h2 style="margin:0">ისევ გჭირდება დახმარება?</h2><a class="btn" href="https://github.com/varazashvilitekla-blip/cofound-lab-agent/issues" target="_blank" rel="noopener">მოგვწერე</a></div>`;
  app.innerHTML = authed ? shell(body, 'help') : `<div style="max-width:1100px;margin:0 auto;padding:28px"><a href="#/"><img src="/static/img/logo-dark.png" style="height:34px" alt=""></a><div style="margin-top:18px">${body}</div></div>`;
  $('#hq').oninput = (e) => { const q = e.target.value.toLowerCase(); $$('#hl details').forEach((d) => { d.style.display = d.textContent.toLowerCase().includes(q) ? '' : 'none'; if (q) d.open = true; }); };
}
function rulesPage() {
  const body = `<div class="card" style="max-width:820px"><h1>წესები და კონფიდენციალურობა</h1>
    <h3>საზოგადოების წესები</h3><ul><li>იყავი პატიოსანი პროფილში: მიუთითე მხოლოდ ის, რაც მართლა იცი.</li><li>საცდელ პროექტში შეასრულე ის, რაზეც შეთანხმდით, ან დროულად თქვი, თუ ვერ ასწრებ.</li>
      <li>რივიუ დაწერე ფაქტებზე დაყრდნობით, შეურაცხყოფის გარეშე.</li><li>არ გამოიყენო სხვისი იდეა თანხმობის გარეშე.</li></ul>
    <h3>რა მონაცემებს ვინახავთ</h3><ul><li>ანგარიში: სახელი, ელფოსტა, პაროლის ჰეში (თავად პაროლს არ ვინახავთ).</li><li>პროფილი: ის ველები, რომლებიც შენ დაადასტურე. CV-ის ფაილი დამუშავების შემდეგ იშლება.</li>
      <li>პროექტები, დავალებები, ჩატი და რივიუები. რივიუს ავტორი პლატფორმაზე არავის უჩანს.</li><li>AI-ის მოთხოვნები მუშავდება Groq-ის სერვისით. საქართველოს უქმე დღეები Nager.Date-დან მოდის.</li></ul>
    <p class="muted small">ეს არის სასწავლო MVP (BTU). მონაცემები ინახება Google Sheets-ში და არ გამოიყენება კომერციული მიზნით.</p></div>`;
  app.innerHTML = ME ? shell(body, 'help') : `<div style="max-width:900px;margin:0 auto;padding:28px"><a href="#/"><img src="/static/img/logo-dark.png" style="height:34px" alt=""></a><div style="margin-top:18px">${body}</div></div>`;
}

route();
