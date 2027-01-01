/* Filament-Station – Weboberfläche (ohne Fremdbibliotheken, läuft komplett offline im Heimnetz) */
const $ = (s, e = document) => e.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (n, d = 0) => (n == null || isNaN(n)) ? '–' : Number(n).toLocaleString('de-DE', {minimumFractionDigits: d, maximumFractionDigits: d});
const money = n => fmt(n, 2) + ' ' + (SET.currency || '€');
const dt = ts => ts ? new Date(ts * 1000).toLocaleString('de-DE', {day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit'}) : '–';
const dur = h => { const m = Math.round(h * 60); return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; };

let SET = {}, CAT = null, SCALE = {state: 'offline', weight_g: null, stable: false}, TAB = 'weigh', TIMER = null;

async function api(path, opt = {}) {
  const o = {headers: {'Content-Type': 'application/json'}, ...opt};
  if (o.body && typeof o.body !== 'string') o.body = JSON.stringify(o.body);
  const r = await fetch(path, o);
  if (r.status === 401) { location.href = '/login'; throw new Error('Anmeldung nötig'); }
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (e) {} toast(m); throw new Error(m); }
  return r.json();
}
function toast(t, ms = 2600) { const e = $('#toast'); e.textContent = t; e.classList.remove('hidden'); clearTimeout(toast.t); toast.t = setTimeout(() => e.classList.add('hidden'), ms); }
function sheet(html, onOpen) { $('#sheet').innerHTML = html; $('#sheetBg').classList.remove('hidden'); onOpen && onOpen($('#sheet')); }
function closeSheet() { $('#sheetBg').classList.add('hidden'); $('#sheet').innerHTML = ''; }
$('#sheetBg').addEventListener('click', e => { if (e.target.id === 'sheetBg') closeSheet(); });

/* ---------------------------------------------------------------- Navigation */
function go(t) {
  TAB = t; clearInterval(TIMER); TIMER = null;
  document.querySelectorAll('#nav button').forEach(b => b.classList.toggle('act', b.dataset.t === t));
  ({weigh: viewWeigh, spools: viewSpools, printers: viewPrinters, prints: viewPrints, stats: viewStats, more: viewMore})[t]();
  scrollTo(0, 0);
}
document.querySelectorAll('#nav button').forEach(b => b.onclick = () => go(b.dataset.t));

/* ---------------------------------------------------------------- Waage (Live) */
function updateChip() {
  const c = $('#chip'), t = $('#chipText');
  if (SCALE.state === 'on') { c.className = 'chip ' + (SCALE.stable ? 'on' : 'wait'); t.textContent = fmt(SCALE.weight_g, 1) + ' g' + (SCALE.stable ? '' : ' …'); }
  else if (SCALE.state === 'off') { c.className = 'chip wait'; t.textContent = 'Waage aus'; }
  else { c.className = 'chip off'; t.textContent = 'Keine Waage'; }
}
function startScale() {
  const es = new EventSource('/api/scale/stream');
  let prev = '';
  es.onmessage = e => { SCALE = JSON.parse(e.data); updateChip(); if (TAB === 'weigh') updateWeigh(); if (e.data !== prev) { prev = e.data; wake(); } };
  es.onerror = () => { SCALE = {state: 'offline'}; updateChip(); };
}

/* ---------------------------------------------------------------- Wiegen */
let lastSuggestKey = '';
function viewWeigh() {
  $('#main').innerHTML = `
  <div class="card scaleBox">
    <div class="big" id="bw">–</div>
    <div class="center mut" id="bs"></div>
  </div>
  <div id="sug"></div>
  <div class="row wrap">
    <button class="b sp" id="bPick">Spule wählen …</button>
    <button class="b p sp" id="bNew">Neue Spule anlegen</button>
  </div>
  <button class="b full" id="bScan" style="margin-top:8px">📷 Spule scannen (EAN oder Etikett)</button>
  <p class="mut small center" style="margin-top:18px">Tipp: Mit einem USB-Scanner am Rechner einfach das Etikett scannen (FS-12).</p>`;
  $('#bScan').onclick = () => scanSheet(handleCode);
  $('#bPick').onclick = () => pickSpool(s => weighSheet(s));
  $('#bNew').onclick = () => newSpoolSheet(true);
  lastSuggestKey = '';
  updateWeigh();
}
function scaleHint() {
  if (SCALE.state === 'offline') return 'Keine Verbindung zur Waage. Läuft die Brücke auf dem Rechner mit der Waage?';
  if (SCALE.state === 'off') return 'Waage aus. Taste an der Waage drücken.' + (SCALE.note ? ` (${SCALE.note})` : '');
  if (SCALE.weight_g < 30) return 'Spule auf die Waage legen.';
  return SCALE.stable ? 'Gewicht steht.' : 'Wiegt …';
}
async function updateWeigh() {
  const bw = $('#bw'); if (!bw) return;
  if (SCALE.state === 'on') bw.innerHTML = `${fmt(SCALE.weight_g, 1)}<small> g</small>`; else bw.innerHTML = '–';
  $('#bs').textContent = scaleHint() + (SCALE.source ? `  ·  ${SCALE.source}` : '');
  const box = $('#sug');
  if (!(SCALE.state === 'on' && SCALE.stable && SCALE.weight_g >= 30)) { if (SCALE.state !== 'on' || SCALE.weight_g < 30) box.innerHTML = ''; lastSuggestKey = ''; return; }
  const key = String(SCALE.weight_g); if (key === lastSuggestKey) return; lastSuggestKey = key;
  const list = await api('/api/suggest?weight=' + SCALE.weight_g);
  if (!$('#sug')) return;
  $('#sug').innerHTML = list.length
    ? '<h3>Passt zu</h3>' + list.map(s => `<div class="card click row" data-id="${s.id}">${swatch(s.color_hex)}<div class="sp"><b>#${s.id} ${esc(s.brand)} ${esc(s.material)}</b><div class="mut small">${esc(s.color_name)} · erwartet ${fmt(s.expected_g, 0)} g (${s.diff_g > 0 ? '+' : ''}${fmt(s.diff_g, 0)} g)</div></div><span class="tag acc">Rest ${fmt(SCALE.weight_g - s.tare_g, 0)} g</span></div>`).join('')
    : '<div class="card mut center">Keine Spule passt zu diesem Gewicht. Wähle eine aus oder lege eine neue an.</div>';
  $('#sug').querySelectorAll('[data-id]').forEach(e => e.onclick = async () => weighSheet(await api('/api/spools/' + e.dataset.id)));
}
const swatch = (hex, sm) => `<span class="swatch ${sm ? 'sm' : ''}" style="background:${esc(hex || '#888')}"></span>`;

function weighSheet(s, gross) {
  gross = gross ?? (SCALE.state === 'on' ? SCALE.weight_g : '');
  sheet(`<h2>#${s.id} ${esc(s.brand)} ${esc(s.material)}</h2>
    <div class="row">${swatch(s.color_hex)}<div class="mut">${esc(s.color_name)} · bisher ${fmt(s.remaining_g, 0)} g</div></div>
    <label>Gewicht auf der Waage (Spule + Filament), g</label><input id="gr" type="number" step="0.1" value="${gross}">
    <label>Leergewicht der Spule, g</label><input id="ta" type="number" step="0.1" value="${s.tare_g}">
    <div class="card center" style="margin-top:12px"><div class="mut small">Rest</div><div class="big" style="font-size:44px" id="rest">–</div></div>
    <button class="b p full" id="ok">Buchen</button>
    <div class="row" style="margin-top:10px"><button class="b sp" id="empty">Das ist die leere Spule</button><button class="b sp" id="x">Abbrechen</button></div>`, el => {
    const calc = () => { const r = (+$('#gr').value) - (+$('#ta').value); $('#rest').innerHTML = isNaN(r) || $('#gr').value === '' ? '–' : `${fmt(Math.max(0, r), 1)}<small> g</small>`; };
    $('#gr').oninput = $('#ta').oninput = calc; calc();
    $('#x').onclick = closeSheet;
    $('#ok').onclick = async () => {
      if ($('#gr').value === '') return toast('Gewicht fehlt');
      const g = +$('#gr').value, ta = +$('#ta').value;  // vor dem Schließen lesen
      if (ta !== s.tare_g) await api(`/api/spools/${s.id}/tare`, {method: 'POST', body: {tare_g: ta}});
      await api(`/api/spools/${s.id}/weigh`, {method: 'POST', body: {gross_g: g}});
      closeSheet(); toast(`#${s.id} gebucht: Rest ${fmt(Math.max(0, g - ta), 0)} g`); lastSuggestKey = ''; if (TAB === 'weigh') updateWeigh(); else go(TAB);
    };
    $('#empty').onclick = async () => {
      if ($('#gr').value === '') return toast('Gewicht fehlt');
      const g = +$('#gr').value;
      await api(`/api/spools/${s.id}/tare`, {method: 'POST', body: {tare_g: g}});
      closeSheet(); toast(`Leergewicht #${s.id}: ${fmt(g, 1)} g gespeichert`);
    };
  });
}

async function pickSpool(cb, filter) {
  const all = (await api('/api/spools')).filter(filter || (() => true));
  sheet(`<h2>Spule wählen</h2><input id="q" placeholder="Nummer, Marke, Material, Farbe …" autocomplete="off"><div id="pl" style="margin-top:10px"></div>`, () => {
    const draw = () => {
      const q = $('#q').value.toLowerCase().trim();
      const rows = all.filter(s => !q || `#${s.id} ${s.brand} ${s.material} ${s.color_name} ${s.location}`.toLowerCase().includes(q)).slice(0, 60);
      $('#pl').innerHTML = rows.map(s => `<div class="card click row" data-id="${s.id}">${swatch(s.color_hex)}<div class="sp"><b>#${s.id} ${esc(s.brand)} ${esc(s.material)}</b><div class="mut small">${esc(s.color_name)} · ${fmt(s.remaining_g, 0)} g${s.location ? ' · ' + esc(s.location) : ''}</div></div></div>`).join('') || '<p class="mut center">Nichts gefunden.</p>';
      $('#pl').querySelectorAll('[data-id]').forEach(e => e.onclick = () => { const s = all.find(x => x.id == e.dataset.id); closeSheet(); cb(s); });
    };
    $('#q').oninput = draw; draw(); $('#q').focus();
  });
}

/* ---------------------------------------------------------------- Neue Spule */
async function newSpoolSheet(fromScale, template) {
  CAT = CAT || await api('/api/catalog');
  const t = template || {};
  let sel = {hex: t.color_hex || CAT.colors[0].hex, cname: t.color_name || CAT.colors[0].name};
    sheet(`<h2>Neue Spule</h2>
    <div class="seg" id="seg"><button data-v="1" class="act">Neu, verschlossen</button><button data-v="0">Angebrochen</button></div>
    <div class="two"><div><label>Hersteller</label><input id="brand" class="picker" readonly value="${esc(t.brand || 'Bambu Lab')}"></div>
    <div><label>Material</label><input id="mat" class="picker" readonly value="${esc(t.material || '')}" placeholder="Antippen zum Wählen"></div></div>
    <label>Farbe <span class="mut small" id="colSrc"></span></label><input id="colQ" class="hidden" placeholder="Farbe suchen …" style="margin-bottom:8px"><div class="colors" id="cols" style="max-height:190px;overflow:auto"></div>
    <div id="sizeBox" class="hidden"><label>Größe</label><select id="sz"></select><div class="warn" id="tareNote"></div></div>
    <div class="two"><div><label>Farbname</label><input id="cname" value="${esc(sel.cname)}"></div><div><label>Eigene Farbe</label><input id="chex" type="color" value="${esc(sel.hex.length === 7 ? sel.hex : '#888888')}" style="padding:4px;height:46px"></div></div>
    <div class="two"><div><label>Filament netto, g</label><input id="net" type="number" value="${t.net_g || 1000}"></div><div><label>Leergewicht Spule, g</label><input id="tare" type="number" value="${t.tare_g || 250}"></div></div>
    <div id="openBox" class="hidden"><label>Gewicht auf der Waage (Spule + Filament), g</label><div class="row"><input id="gross" type="number" step="0.1"><button class="b s" id="fromScale">Waage</button></div><div class="mut small" id="restInfo"></div></div>
    <div class="two"><div><label>Preis, ${esc(SET.currency || '€')} je Spule</label><input id="price" type="number" step="0.01"></div><div><label>Lagerort</label><input id="loc"></div></div>
    <div class="two"><div><label>Anzahl gleicher Spulen</label><input id="cnt" type="number" min="1" max="50" value="1"></div><div><label>EAN / Code (optional)</label><input id="ean" value="${esc(t.ean || '')}"></div></div>
    <button class="b p full" id="ok" style="margin-top:14px">Anlegen und Etikett drucken</button>
    <button class="b full" id="ok2" style="margin-top:8px">Nur anlegen</button>`, () => {
    let sealed = 1;
    const cols = $('#cols');
    const imported = () => (CAT.colors_by && CAT.colors_by[$('#brand').value] && CAT.colors_by[$('#brand').value][$('#mat').value]) || null;
    let curColor = null;
    const applySize = i => { const z = curColor && curColor.sizes[i]; if (!z) return; $('#net').value = z.net_g; if (z.tare_g) $('#tare').value = z.tare_g; $('#ean').value = z.gtin || ''; $('#tareNote').textContent = z.tare_g ? '' : 'Leergewicht dieser Größe ist nicht hinterlegt. Wert prüfen oder später die leere Spule wiegen.'; calc(); };
    const drawCols = () => {
      const list = imported(), q = $('#colQ').value.toLowerCase();
      $('#colSrc').textContent = list ? `· ${list.length} Farben aus dem Katalog` : '';
      $('#colQ').classList.toggle('hidden', !(list && list.length > 24));
      const items = (list || CAT.colors.map(c => ({name: c.name, hex: c.hex}))).filter(c => !q || c.name.toLowerCase().includes(q));
      cols.innerHTML = items.map((c, i) => `<span class="swatch ${c.hex.toLowerCase() === sel.hex.toLowerCase() && c.name === sel.cname ? 'sel' : ''}" title="${esc(c.name)}" data-i="${i}" style="background:${c.hex}"></span>`).join('') || '<span class="mut small">Keine Farbe gefunden.</span>';
      cols.querySelectorAll('.swatch').forEach(e => e.onclick = () => {
        const c = items[+e.dataset.i]; sel = {hex: c.hex, cname: c.name}; curColor = c.sizes ? c : null;
        $('#cname').value = c.name; $('#chex').value = c.hex.slice(0, 7);
        const sb = $('#sizeBox'); sb.classList.toggle('hidden', !(c.sizes && c.sizes.length > 1));
        if (c.sizes) { $('#sz').innerHTML = c.sizes.map((z, k) => `<option value="${k}">${fmt(z.net_g, 0)} g${z.tare_g ? ' (Spule ' + fmt(z.tare_g, 0) + ' g)' : ''}</option>`).join(''); const k = Math.max(0, c.sizes.findIndex(z => z.net_g === 1000)); $('#sz').value = k; applySize(k); }
        drawCols();
      });
    };
    $('#colQ').oninput = drawCols; $('#sz').onchange = () => applySize(+$('#sz').value);
    drawCols();
    $('#chex').oninput = () => { sel.hex = $('#chex').value; drawCols(); };
    pickField($('#brand'), 'Hersteller', () => Object.keys(CAT.brands));
    pickField($('#mat'), 'Filamentart', () => Object.keys(CAT.brands[$('#brand').value] || {}));
    const defaults = () => { const m = (CAT.brands[$('#brand').value] || {})[$('#mat').value]; if (m) { $('#net').value = m.net_g; if (m.tare_g) $('#tare').value = m.tare_g; calc(); } };
    $('#brand').oninput = () => { $('#mat').value = ''; defaults(); drawCols(); }; $('#mat').oninput = () => { defaults(); drawCols(); };
    const calc = () => { const r = (+$('#gross').value) - (+$('#tare').value); $('#restInfo').textContent = $('#gross').value ? `Rest: ${fmt(Math.max(0, r), 0)} g` : ''; };
    $('#gross').oninput = $('#tare').oninput = calc;
    $('#fromScale').onclick = () => { if (SCALE.state === 'on') { $('#gross').value = SCALE.weight_g; calc(); } else toast('Waage nicht verfügbar'); };
    $('#seg').querySelectorAll('button').forEach(b => b.onclick = () => { sealed = +b.dataset.v; $('#seg').querySelectorAll('button').forEach(x => x.classList.toggle('act', x === b)); $('#openBox').classList.toggle('hidden', !!sealed); if (!sealed && fromScale && SCALE.state === 'on' && SCALE.weight_g > 30) { $('#gross').value = SCALE.weight_g; calc(); } });
    const save = async print => {
      if (!$('#mat').value.trim()) return toast('Material fehlt');
      const body = {brand: $('#brand').value.trim(), material: $('#mat').value.trim(), color_name: $('#cname').value.trim(), color_hex: sel.hex,
        net_g: +$('#net').value, tare_g: +$('#tare').value, price: $('#price').value, location: $('#loc').value, ean: $('#ean').value.trim(), count: +$('#cnt').value || 1, sealed: !!sealed};
      if (!sealed) { if (!$('#gross').value) return toast('Gewicht fehlt'); body.remaining_g = Math.max(0, +$('#gross').value - body.tare_g); body.from_scale = true; }
      const r = await api('/api/spools', {method: 'POST', body});
      CAT = null; closeSheet(); toast(`${r.ids.length} Spule(n) angelegt: #${r.ids.join(', #')}`);
      if (print) window.open('/labels?ids=' + r.ids.join(','), '_blank');
      go(TAB === 'weigh' ? 'weigh' : 'spools');
    };
    $('#ok').onclick = () => save(true); $('#ok2').onclick = () => save(false);
  });
}

/* ---------------------------------------------------------------- Spulen */
let SPF = {q: '', mat: '', sort: 'id'};
async function viewSpools() {
  const all = await api('/api/spools');
  const mats = [...new Set(all.map(s => s.material))].sort();
  $('#main').innerHTML = `<div class="row" style="margin-bottom:12px"><h2 class="sp" style="margin:0">Spulen <span class="mut" style="font-size:16px">${all.length}</span></h2><button class="b p s" id="add">+ Neu</button></div>
    <div class="two"><input id="q" placeholder="Suchen …" value="${esc(SPF.q)}"><select id="fm"><option value="">Alle Materialien</option>${mats.map(m => `<option ${SPF.mat === m ? 'selected' : ''}>${esc(m)}</option>`).join('')}</select></div>
    <div class="row" style="margin:10px 0"><div class="seg sp" id="so"><button data-s="id">Nummer</button><button data-s="rest">Füllstand</button><button data-s="name">Name</button></div></div>
    <div class="grid" id="list"></div><div class="row" style="margin-top:14px"><a class="b sp" href="/labels" target="_blank">Alle Etiketten drucken</a><button class="b sp" id="arch">Archiv</button></div>`;
  const draw = () => {
    const q = SPF.q.toLowerCase();
    let rows = all.filter(s => (!SPF.mat || s.material === SPF.mat) && (!q || `#${s.id} ${s.brand} ${s.material} ${s.color_name} ${s.location}`.toLowerCase().includes(q)));
    rows.sort(SPF.sort === 'rest' ? (a, b) => a.pct - b.pct : SPF.sort === 'name' ? (a, b) => (a.brand + a.material).localeCompare(b.brand + b.material) : (a, b) => b.id - a.id);
    $('#list').innerHTML = rows.map(s => `<div class="card click" data-id="${s.id}"><div class="row">${swatch(s.color_hex)}<div class="sp"><b>#${s.id} ${esc(s.brand)} ${esc(s.material)}</b><div class="mut small">${esc(s.color_name)}${s.location ? ' · ' + esc(s.location) : ''}</div></div><div style="text-align:right"><b>${fmt(s.remaining_g, 0)} g</b><div class="mut small">${s.pct}%</div></div></div>
      <div class="bar ${s.pct < 10 ? 'low' : s.pct < 25 ? 'mid' : ''}" style="margin-top:10px"><i style="width:${Math.min(100, s.pct)}%"></i></div>
      <div class="row wrap" style="margin-top:8px;gap:6px">${s.sealed ? '<span class="tag">verschlossen</span>' : ''}${s.in_printer ? `<span class="tag acc">im ${esc(s.in_printer.name)}</span>` : ''}${s.too_long_open ? '<span class="tag warn">lange offen</span>' : ''}</div></div>`).join('') || '<p class="mut">Keine Spulen. Lege die erste mit „+ Neu“ an.</p>';
    $('#list').querySelectorAll('[data-id]').forEach(e => e.onclick = () => spoolSheet(e.dataset.id));
    $('#so').querySelectorAll('button').forEach(b => b.classList.toggle('act', b.dataset.s === SPF.sort));
  };
  $('#q').oninput = e => { SPF.q = e.target.value; draw(); };
  $('#fm').onchange = e => { SPF.mat = e.target.value; draw(); };
  $('#so').querySelectorAll('button').forEach(b => b.onclick = () => { SPF.sort = b.dataset.s; draw(); });
  $('#add').onclick = () => newSpoolSheet(false);
  $('#arch').onclick = archiveSheet;
  draw();
}
async function archiveSheet() {
  const rows = await api('/api/spools?archived=1');
  sheet(`<h2>Archiv</h2>${rows.map(s => `<div class="card row">${swatch(s.color_hex)}<div class="sp"><b>#${s.id} ${esc(s.brand)} ${esc(s.material)}</b><div class="mut small">${esc(s.color_name)}</div></div><button class="b s" data-r="${s.id}">Zurückholen</button></div>`).join('') || '<p class="mut">Leer.</p>'}`, el => el.querySelectorAll('[data-r]').forEach(b => b.onclick = async () => { await api(`/api/spools/${b.dataset.r}/restore`, {method: 'POST'}); closeSheet(); viewSpools(); }));
}
async function spoolSheet(id) {
  const s = await api('/api/spools/' + id);
  const iso = ts => ts ? new Date(ts * 1000).toISOString().slice(0, 10) : '';
  sheet(`<div class="row"><h2 class="sp">#${s.id} ${esc(s.brand)} ${esc(s.material)}</h2><button class="b s" id="x">Schließen</button></div>
    <div class="row">${swatch(s.color_hex)}<div class="sp"><b style="font-size:28px">${fmt(s.remaining_g, 0)} g</b> <span class="mut">von ${fmt(s.net_g, 0)} g (${s.pct}%)</span></div></div>
    <div class="row wrap" style="margin:10px 0"><button class="b p sp" id="w">Wiegen</button><a class="b sp" href="/labels?ids=${s.id}" target="_blank">Etikett</a></div>
    <div class="two"><div><label>Hersteller</label><input id="f_brand" value="${esc(s.brand)}"></div><div><label>Material</label><input id="f_material" value="${esc(s.material)}"></div></div>
    <div class="two"><div><label>Farbname</label><input id="f_color_name" value="${esc(s.color_name)}"></div><div><label>Farbe</label><input id="f_color_hex" type="color" value="${esc((s.color_hex || '#888888').slice(0, 7))}" style="padding:4px;height:46px"></div></div>
    <div class="two"><div><label>Rest, g</label><input id="f_remaining_g" type="number" step="0.1" value="${s.remaining_g.toFixed(1)}"></div><div><label>Leergewicht, g</label><input id="f_tare_g" type="number" step="0.1" value="${s.tare_g}"></div></div>
    <div class="two"><div><label>Netto, g</label><input id="f_net_g" type="number" value="${s.net_g}"></div><div><label>Preis</label><input id="f_price" type="number" step="0.01" value="${s.price ?? ''}"></div></div>
    <div class="two"><div><label>Lagerort</label><input id="f_location" value="${esc(s.location)}"></div><div><label>EAN / Code</label><input id="f_ean" value="${esc(s.ean)}"></div></div>
    <div class="two"><div><label>Geöffnet am</label><input id="f_opened" type="date" value="${iso(s.opened_at)}"></div><div><label>Zuletzt getrocknet</label><input id="f_dried" type="date" value="${iso(s.dried_at)}"></div></div>
    <label>Notiz</label><textarea id="f_notes" rows="2">${esc(s.notes)}</textarea>
    <button class="b p full" id="save" style="margin-top:12px">Speichern</button>
    <div class="row" style="margin-top:8px"><button class="b sp" id="dry">Heute getrocknet</button><button class="b d sp" id="arc">Archivieren</button></div>
    <h3>Verlauf</h3>${s.history.map(h => `<div class="row small" style="padding:6px 0;border-top:1px solid var(--line)"><span class="mut" style="width:105px">${dt(h.ts)}</span><span class="sp">${esc(h.note || {print: 'Druck', weigh: 'Gewogen', manual: 'Geändert', new: 'Angelegt', tare: 'Leergewicht'}[h.kind] || h.kind)}</span><b>${h.delta_g ? (h.delta_g > 0 ? '+' : '') + fmt(h.delta_g, 1) + ' g' : ''}</b><span class="mut" style="width:70px;text-align:right">${fmt(h.remaining_g, 0)} g</span></div>`).join('')}`, () => {
    $('#x').onclick = closeSheet; $('#w').onclick = () => { closeSheet(); weighSheet(s); };
    api('/api/catalog').then(cat => { if (!$('#f_brand')) return; pickField($('#f_brand'), 'Hersteller', () => Object.keys(cat.brands)); pickField($('#f_material'), 'Filamentart', () => Object.keys(cat.brands[$('#f_brand').value] || {})); });
    $('#save').onclick = async () => {
      const g = k => $('#f_' + k).value, d = v => v ? new Date(v + 'T12:00:00').getTime() / 1000 : '';
      await api('/api/spools/' + id, {method: 'PUT', body: {brand: g('brand'), material: g('material'), color_name: g('color_name'), color_hex: g('color_hex'), remaining_g: +g('remaining_g'), tare_g: +g('tare_g'), net_g: +g('net_g'), price: g('price'), location: g('location'), ean: g('ean'), opened_at: d(g('opened')), dried_at: d(g('dried')), notes: g('notes')}});
      closeSheet(); toast('Gespeichert'); go(TAB);
    };
    $('#dry').onclick = async () => { await api(`/api/spools/${id}/dried`, {method: 'POST'}); closeSheet(); toast('Als getrocknet vermerkt'); go(TAB); };
    $('#arc').onclick = async () => { if (confirm('Spule archivieren? (leer / entsorgt)')) { await api('/api/spools/' + id, {method: 'DELETE'}); closeSheet(); go(TAB); } };
  });
}

/* ---------------------------------------------------------------- Drucker */
async function viewPrinters() {
  const draw = async () => {
    if (TAB !== 'printers') return;
    const [pr, sp] = await Promise.all([api('/api/printers'), api('/api/spools')]);
    window._sp = sp;
    $('#main').innerHTML = `<h2>Drucker</h2>` + (pr.length ? pr.map(p => printerCard(p, sp)).join('') : '<div class="card mut">Noch kein Drucker. Unter „Mehr“ › Einstellungen hinzufügen.</div>');
    document.querySelectorAll('[data-light]').forEach(b => b.onclick = async () => { await api(`/api/printers/${b.dataset.light}/light`, {method: 'POST', body: {on: b.dataset.on === '1'}}); toast('Licht umgeschaltet'); });
    document.querySelectorAll('[data-slot]').forEach(sel => sel.onchange = async () => { const [pid, ams, slot] = sel.dataset.slot.split('/'); await api(`/api/printers/${pid}/slots/${ams}/${slot}`, {method: 'PUT', body: {spool_id: sel.value ? +sel.value : null}}); toast('Zugeordnet'); draw(); });
    document.querySelectorAll('[data-cam]').forEach(b => b.onclick = () => { sheet(`<div class="row"><h2 class="sp">Live-Bild</h2><button class="b s" id="x">Schließen</button></div><img src="/api/printers/${b.dataset.cam}/camera.mjpg" style="width:100%;border-radius:12px;background:#000;min-height:200px" onerror="this.alt='Kein Bild. Kamera nicht erreichbar.'">`, () => $('#x').onclick = closeSheet); });
  };
  await draw(); TIMER = setInterval(() => { if (!$('#sheetBg').classList.contains('hidden') || document.activeElement?.tagName === 'SELECT') return; draw(); }, 4000);
}
function printerCard(p, sp) {
  const st = {IDLE: ['bereit', ''], RUNNING: ['druckt', 'acc'], PAUSE: ['pausiert', 'warn'], FINISH: ['fertig', 'ok'], FAILED: ['Fehler', 'bad'], PREPARE: ['bereitet vor', 'acc']}[p.gcode_state] || [p.gcode_state || '–', ''];
  const taken = new Set(p.trays.map(t => t.spool?.id).filter(Boolean));
  const running = ['RUNNING', 'PAUSE', 'PREPARE'].includes(p.gcode_state);
  return `<div class="card"><div class="row"><b class="sp" style="font-size:18px">${esc(p.name)}</b>${p.connected ? `<span class="tag ${st[1]}">${st[0]}</span>` : `<span class="tag bad">${esc(p.error || 'offline')}</span>`}</div>
  ${running ? `<div style="margin:12px 0"><div class="row"><b class="sp">${esc(p.name_job)}</b><span class="mut">${p.percent}% · noch ${dur(p.remaining_min / 60)}</span></div><div class="bar" style="margin-top:8px"><i style="width:${p.percent}%"></i></div><div class="mut small" style="margin-top:6px">Schicht ${p.layer}/${p.layers} · Düse ${fmt(p.nozzle, 0)}° · Bett ${fmt(p.bed, 0)}°</div></div>` : (p.connected ? `<div class="mut small" style="margin:6px 0">Düse ${fmt(p.nozzle, 0)}° · Bett ${fmt(p.bed, 0)}°</div>` : '')}
  <div class="row wrap" style="margin:8px 0">${p.connected ? `<button class="b s" data-light="${p.id}" data-on="${p.light ? 0 : 1}">Licht ${p.light ? 'aus' : 'an'}</button>` : ''}${p.ip ? `<button class="b s" data-cam="${p.id}">Live-Bild</button>` : ''}${p.humidity.length ? `<span class="mut small">Feuchte-Stufe ${p.humidity.map(h => h.level).join('/')} (1 trocken – 5 feucht)</span>` : ''}</div>
  ${p.trays.map(t => `<div class="tray">${swatch(t.color)}<div class="sp"><b>${t.ams === 255 ? 'Extern' : `AMS ${t.ams + 1} · Fach ${t.slot + 1}`}</b> <span class="mut">${esc(t.sub || t.type || 'leer')}</span>${p.tray_now == String(t.slot) && running ? ' <span class="tag acc">aktiv</span>' : ''}
    ${t.warn ? `<div class="warn">⚠ ${esc(t.warn)}</div>` : ''}</div>
    <select data-slot="${p.id}/${t.ams}/${t.slot}" style="width:48%"><option value="">– keine Spule –</option>${sp.filter(s => !taken.has(s.id) || s.id === t.spool?.id).map(s => `<option value="${s.id}" ${t.spool?.id === s.id ? 'selected' : ''}>#${s.id} ${esc(s.brand)} ${esc(s.material)} ${esc(s.color_name)} (${fmt(s.remaining_g, 0)} g)</option>`).join('')}</select></div>`).join('') || '<div class="mut small">Keine AMS-Daten (Drucker nicht verbunden).</div>'}</div>`;
}

/* ---------------------------------------------------------------- Drucke / Verlauf */
async function viewPrints() {
  const rows = await api('/api/prints');
  const todo = rows.filter(p => p.needs_decision || p.no_usage);
  $('#main').innerHTML = `<h2>Drucke</h2>${todo.length ? `<div class="card" style="border-color:var(--warn)"><b>${todo.length} Druck(e) warten auf eine Entscheidung</b><div class="mut small">Verbrauch prüfen und buchen.</div></div>` : ''}
  ${rows.map(p => `<div class="card click" data-id="${p.id}"><div class="row"><b class="sp">${esc(p.name)}</b>${statusTag(p)}</div>
   <div class="mut small" style="margin-top:4px">${dt(p.started_at)} · ${esc(p.printer)} · ${dur(p.duration_h)}${p.project ? ' · ' + esc(p.project) : ''}</div>
   <div class="row" style="margin-top:8px"><span>${fmt(p.grams, 1)} g</span><span class="sp"></span><b>${money(p.cost_total)}</b></div></div>`).join('') || '<p class="mut">Noch keine Drucke. Sobald ein Druck läuft, erscheint er hier.</p>'}`;
  $('#main').querySelectorAll('[data-id]').forEach(e => e.onclick = () => printSheet(e.dataset.id));
}
function statusTag(p) {
  if (p.status === 'running') return '<span class="tag acc">läuft</span>';
  if (p.scrap) return '<span class="tag bad">Ausschuss</span>';
  if (p.no_usage) return '<span class="tag warn">Verbrauch fehlt</span>';
  if (p.needs_decision) return '<span class="tag warn">offen</span>';
  if (p.status === 'failed' || p.status === 'cancelled') return '<span class="tag bad">abgebrochen</span>';
  return p.booked ? '<span class="tag ok">gebucht</span>' : '<span class="tag">–</span>';
}
async function printSheet(id) {
  const [p, sp, pj] = await Promise.all([api('/api/prints/' + id), api('/api/spools'), api('/api/projects')]);
  const opts = sel => `<option value="">– Spule wählen –</option>` + sp.map(s => `<option value="${s.id}" ${sel == s.id ? 'selected' : ''}>#${s.id} ${esc(s.brand)} ${esc(s.material)} ${esc(s.color_name)} (${fmt(s.remaining_g, 0)} g)</option>`).join('');
  sheet(`<div class="row"><h2 class="sp">${esc(p.name)}</h2><button class="b s" id="x">Schließen</button></div>
   <div class="mut small">${dt(p.started_at)} · ${esc(p.printer)} · ${dur(p.duration_h)} · ${p.status}${p.status !== 'finished' && p.status !== 'running' ? ` (bei ${fmt(p.progress, 0)}%; Verbrauch nach Fortschritt geschätzt)` : ''}</div>
   <h3>Verbrauch</h3>
   ${p.usage.map(u => `<div class="card" data-u="${u.id}"><div class="row">${swatch(u.color_hex, 1)}<b class="sp">${esc(u.material || 'Filament')} ${u.booked ? '<span class="tag ok">gebucht</span>' : ''}</b>${u.booked ? '' : `<button class="b s d" data-del="${u.id}">×</button>`}</div>
     <select class="us" ${u.booked ? 'disabled' : ''}>${opts(u.spool_id)}</select>
     <div class="two"><div><label>Gramm</label><input class="ug" type="number" step="0.1" value="${u.grams}" ${u.booked ? 'disabled' : ''}></div><div><label>davon Spülabfall, g</label><input class="uw" type="number" step="0.1" value="${u.waste_g}" ${u.booked ? 'disabled' : ''}></div></div></div>`).join('') || `<p class="mut small">Kein Verbrauch erfasst.${p.usage_error ? ' Grund: ' + esc(p.usage_error) : ''} Du kannst ihn von Hand hinzufügen${p.printer_id && !p.booked ? ' oder erneut vom Drucker laden' : ''}.</p>`}
   ${p.usage_source ? `<div class="mut small">Quelle: ${esc(p.usage_source)}</div>` : ''}
   ${p.printer_id && !p.booked ? '<button class="b s" id="refetch">Erneut vom Drucker laden</button> ' : ''}<button class="b s" id="addu">+ Verbrauch hinzufügen</button>
   <div class="mut small" id="refmsg"></div>
   <div class="card" style="margin-top:12px"><div class="row small"><span class="sp">Material</span><b>${money(p.cost_material)}</b></div><div class="row small"><span class="sp">Strom</span><b>${money(p.cost_power)}</b></div><div class="row small"><span class="sp">Maschine</span><b>${money(p.cost_machine)}</b></div><div class="row" style="margin-top:6px;border-top:1px solid var(--line);padding-top:6px"><span class="sp">Gesamt</span><b>${money(p.cost_total)}</b></div></div>
   <div class="row wrap">${p.booked ? '<button class="b sp" id="unbook">Buchung zurücknehmen</button>' : '<button class="b p sp" id="book">Speichern und buchen</button>'}</div>
   <label>Projekt</label><select id="pj"><option value="">–</option>${pj.map(j => `<option value="${j.id}" ${p.project_id == j.id ? 'selected' : ''}>${esc(j.name)}</option>`).join('')}</select>
   <label>Notiz</label><input id="nt" value="${esc(p.note)}">
   <div class="row" style="margin-top:10px"><label class="row sp" style="margin:0;color:var(--fg)"><input type="checkbox" id="scrap" style="width:auto" ${p.scrap ? 'checked' : ''}> Ausschuss</label><button class="b d s" id="del">Löschen</button></div>`, () => {
    $('#x').onclick = closeSheet;
    const collect = () => [...document.querySelectorAll('[data-u]')].map(c => ({id: +c.dataset.u, spool_id: c.querySelector('.us').value ? +c.querySelector('.us').value : null, grams: +c.querySelector('.ug').value, waste_g: +c.querySelector('.uw').value}));
    const saveMeta = () => api('/api/prints/' + id, {method: 'PUT', body: {project_id: $('#pj').value, note: $('#nt').value, scrap: $('#scrap').checked ? 1 : 0}});
    $('#pj').onchange = $('#scrap').onchange = $('#nt').onchange = saveMeta;
    document.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => { await api('/api/usage/' + b.dataset.del, {method: 'DELETE'}); printSheet(id); });
    if ($('#refetch')) $('#refetch').onclick = async () => {
      $('#refetch').disabled = true; $('#refmsg').textContent = 'Lade vom Drucker …';
      try {
        const r = await api(`/api/prints/${id}/fetch-usage`, {method: 'POST'});
        if (r.ok) { printSheet(id); } else { $('#refmsg').textContent = 'Nicht möglich: ' + r.message; $('#refetch').disabled = false; }
      } catch (e) { $('#refmsg').textContent = 'Fehler: ' + e.message; $('#refetch').disabled = false; }
    };
    $('#addu').onclick = async () => { await api(`/api/prints/${id}/usage`, {method: 'POST', body: {usages: [...collect(), {grams: 0}]}}); printSheet(id); };
    if ($('#book')) $('#book').onclick = async () => { await saveMeta(); await api(`/api/prints/${id}/usage`, {method: 'POST', body: {usages: collect()}}); const r = await api(`/api/prints/${id}/book`, {method: 'POST'}); const open = r.print.usage.filter(u => !u.booked).length; toast(open ? `${r.booked} gebucht, ${open} ohne Spule offen` : 'Gebucht'); closeSheet(); viewPrints(); };
    if ($('#unbook')) $('#unbook').onclick = async () => { await api(`/api/prints/${id}/unbook`, {method: 'POST'}); toast('Buchung zurückgenommen'); printSheet(id); };
    $('#del').onclick = async () => { if (confirm('Druck löschen? Gebuchter Verbrauch wird zurückgebucht.')) { await api('/api/prints/' + id, {method: 'DELETE'}); closeSheet(); viewPrints(); } };
  });
}

/* ---------------------------------------------------------------- Zahlen */
let RANGE = '30';
async function viewStats() {
  const s = await api('/api/stats?range=' + RANGE);
  const months = Object.entries(s.by_month), maxM = Math.max(1, ...months.map(m => m[1]));
  const bars = (obj, unit) => { const e = Object.entries(obj).sort((a, b) => b[1] - a[1]), mx = Math.max(1e-9, ...e.map(x => x[1])); return e.map(([k, v]) => `<div class="hbar"><span>${esc(k)}</span><div class="bar"><i style="width:${v / mx * 100}%"></i></div><b style="text-align:right">${unit === 'g' ? fmt(v, 0) + ' g' : money(v)}</b></div>`).join('') || '<p class="mut small">Keine Daten.</p>'; };
  $('#main').innerHTML = `<h2>Zahlen</h2><div class="seg" id="rg"><button data-r="30">30 Tage</button><button data-r="365">Jahr</button><button data-r="all">Alles</button></div>
   <div class="tiles" style="margin-top:12px"><div class="tile"><span class="mut small">Drucke</span><b>${s.prints}</b></div><div class="tile"><span class="mut small">Filament</span><b>${fmt(s.grams / 1000, 2)} kg</b></div><div class="tile"><span class="mut small">Kosten</span><b>${money(s.cost)}</b></div><div class="tile"><span class="mut small">Abgebrochen</span><b>${s.failed}</b></div><div class="tile"><span class="mut small">Ausschuss</span><b>${fmt(s.scrap_g, 0)} g</b></div><div class="tile"><span class="mut small">Lagerwert</span><b>${money(s.stock_value)}</b></div></div>
   <div class="card"><h3 style="margin-top:0">Kosten je Monat</h3><div class="chart">${months.map(([m, v]) => `<div><span>${fmt(v, 0)}</span><i style="height:${v / maxM * 80}%"></i><span>${m.slice(5)}/${m.slice(2, 4)}</span></div>`).join('') || '<span class="mut small">Keine Daten.</span>'}</div></div>
   <div class="card"><h3 style="margin-top:0">Verbrauch je Material</h3>${bars(s.by_material, 'g')}</div>
   <div class="card"><h3 style="margin-top:0">Kosten je Drucker</h3>${bars(s.by_printer, '€')}</div>
   <div class="card"><h3 style="margin-top:0">Teuerste Drucke</h3>${s.top.map(t => `<div class="row small" style="padding:6px 0"><span class="sp">${esc(t.name)}</span><span class="mut">${fmt(t.grams, 0)} g</span><b style="width:80px;text-align:right">${money(t.cost)}</b></div>`).join('') || '<span class="mut small">Keine Daten.</span>'}</div>`;
  $('#rg').querySelectorAll('button').forEach(b => { b.classList.toggle('act', b.dataset.r === RANGE); b.onclick = () => { RANGE = b.dataset.r; viewStats(); }; });
}

/* ---------------------------------------------------------------- Mehr */
async function viewMore() {
  $('#main').innerHTML = `<h2>Mehr</h2><div class="grid"><div class="card click" id="m1"><b>Nachkaufen</b><div class="mut small">Was knapp wird</div></div><div class="card click" id="m2"><b>Projekte</b><div class="mut small">Verkaufspreis aus Kosten und Arbeitszeit</div></div><div class="card click" id="m3"><b>Einstellungen</b><div class="mut small">Drucker, Kosten, Waage, Backup</div></div></div>`;
  $('#m1').onclick = viewShopping; $('#m2').onclick = viewProjects; $('#m3').onclick = viewSettings;
}
async function viewShopping() {
  const rows = await api('/api/shopping');
  $('#main').innerHTML = `<div class="row"><button class="b s" onclick="go('more')">‹ Zurück</button></div><h2>Nachkaufen</h2>${rows.map(r => `<div class="card row">${swatch(r.color_hex)}<div class="sp"><b>${esc(r.brand)} ${esc(r.material)}</b><div class="mut small">${esc(r.color_name)} · ${r.spools} Spule(n) · ${fmt(r.remaining_g, 0)} g</div><div class="warn">${esc(r.reason)}</div></div>${r.last_price ? `<span class="mut">${money(r.last_price)}</span>` : ''}</div>`).join('') || '<p class="mut">Alles da. Nichts fällt unter den Mindestbestand.</p>'}`;
}
async function viewProjects() {
  const rows = await api('/api/projects');
  $('#main').innerHTML = `<div class="row"><button class="b s" onclick="go('more')">‹ Zurück</button><span class="sp"></span><button class="b p s" id="np">+ Projekt</button></div><h2>Projekte</h2>${rows.map(p => `<div class="card click" data-id="${p.id}"><div class="row"><b class="sp">${esc(p.name)}</b><b>${money(p.sell_price)}</b></div><div class="mut small">${p.prints} Drucke · ${fmt(p.grams, 0)} g · Druckkosten ${money(p.print_cost)} · Arbeit ${money(p.work_cost)} · Aufschlag ${fmt(p.markup_pct, 0)}%</div></div>`).join('') || '<p class="mut">Noch keine Projekte. Drucke lassen sich im Verlauf einem Projekt zuordnen.</p>'}`;
  const edit = p => sheet(`<h2>${p ? 'Projekt bearbeiten' : 'Neues Projekt'}</h2><label>Name</label><input id="n" value="${esc(p?.name || '')}"><div class="two"><div><label>Arbeitszeit, h</label><input id="h" type="number" step="0.25" value="${p?.work_hours ?? 0}"></div><div><label>Stundensatz</label><input id="r" type="number" step="0.5" value="${p?.hourly_rate ?? 0}"></div></div><label>Aufschlag, %</label><input id="m" type="number" value="${p?.markup_pct ?? 0}"><button class="b p full" id="s" style="margin-top:12px">Speichern</button>${p ? '<button class="b d full" id="d" style="margin-top:8px">Löschen</button>' : ''}`, () => {
    $('#s').onclick = async () => { const b = {name: $('#n').value || 'Projekt', work_hours: +$('#h').value, hourly_rate: +$('#r').value, markup_pct: +$('#m').value}; p ? await api('/api/projects/' + p.id, {method: 'PUT', body: b}) : await api('/api/projects', {method: 'POST', body: b}); closeSheet(); viewProjects(); };
    if (p) $('#d').onclick = async () => { if (confirm('Projekt löschen?')) { await api('/api/projects/' + p.id, {method: 'DELETE'}); closeSheet(); viewProjects(); } };
  });
  $('#np').onclick = () => edit(); $('#main').querySelectorAll('[data-id]').forEach(e => e.onclick = () => edit(rows.find(x => x.id == e.dataset.id)));
}
async function viewSettings() {
  const [s, pr, st] = await Promise.all([api('/api/settings'), api('/api/printers'), api('/api/status')]);
  SET = s;
  $('#main').innerHTML = `<div class="row"><button class="b s" onclick="go('more')">‹ Zurück</button></div><h2>Einstellungen</h2>
  <h3>Drucker</h3>${pr.map(p => `<div class="card click row" data-p="${p.id}"><div class="sp"><b>${esc(p.name)}</b><div class="mut small">${p.demo ? 'Demo-Drucker' : esc(p.ip) + ' · ' + esc(p.model)}</div></div>${p.connected ? '<span class="tag ok">verbunden</span>' : '<span class="tag bad">offline</span>'}</div>`).join('')}<button class="b full" id="addp">+ Drucker hinzufügen</button>
  <h3>Display</h3><div class="card"><label class="row" style="color:var(--fg);margin:0"><input type="checkbox" id="s_cam_on_print" style="width:auto" ${s.cam_on_print ? 'checked' : ''}> Bei Druckstart das Live-Bild des Druckers groß anzeigen</label></div>
  <h3>Nachtmodus</h3><div class="card" id="night"><div class="mut small">Lade …</div></div>
  <h3>Kosten</h3><div class="card"><div class="two"><div><label>Währung</label><input id="s_currency" value="${esc(s.currency)}"></div><div><label>Strompreis je kWh</label><input id="s_power_price_kwh" type="number" step="0.01" value="${s.power_price_kwh}"></div></div>
  <div class="two"><div><label>Leistung des Druckers, W (Durchschnitt)</label><input id="s_printer_watts" type="number" value="${s.printer_watts}"></div><div><label>Maschinenkosten je Stunde</label><input id="s_machine_cost_h" type="number" step="0.01" value="${s.machine_cost_h}"></div></div>
  <div class="two"><div><label>Mindestbestand je Filament, g</label><input id="s_low_stock_g" type="number" value="${s.low_stock_g}"></div><div><label>Werkstattmodus nach, Min (0 = aus)</label><input id="s_idle_workshop_min" type="number" value="${s.idle_workshop_min}"></div></div>
  <label class="row" style="color:var(--fg)"><input type="checkbox" id="s_auto_book" style="width:auto" ${s.auto_book ? 'checked' : ''}> Verbrauch automatisch buchen, wenn die Zuordnung eindeutig ist</label>
  <label>Waage: Gewicht korrigieren um, g (falls die Waage dauerhaft abweicht)</label><input id="s_scale_offset_g" type="number" step="0.1" value="${s.scale_offset_g}">
  <button class="b p full" id="ss" style="margin-top:12px">Speichern</button></div>
  <h3>Katalog</h3><div class="card"><div class="mut small" style="margin-bottom:8px">Bambu Lab, Sunlu, Geeetech und eSun sind fest eingebaut. Weitere Marken lädt der Pi aus der Open Filament Database.</div><div id="catList"><span class="mut small">Lade …</span></div>
  <div class="row wrap" style="margin-top:10px"><button class="b s sp" id="catAdd">+ Marke hinzufügen</button><button class="b s sp" id="catRef">Alle aktualisieren</button></div></div>
  <h3>Waage</h3><div class="card"><div>Status: <b>${{on: 'verbunden', off: 'Waage aus', offline: 'keine Verbindung'}[st.scale.state]}</b>${st.scale.source ? ' · ' + esc(st.scale.source) : ''}${st.scale.note ? '<br><span class="mut small">' + esc(st.scale.note) + '</span>' : ''}</div>
  <p class="mut small">Die Dymo-Waage steckt per USB direkt am Pi. Waage einschalten, die Verbindung kommt von selbst.</p></div>
  <h3>Netzwerk und Fernzugriff</h3><div class="card" id="net"><div class="mut small">Lade …</div></div>
  <h3>Update</h3><div class="card"><div id="upd" class="mut small">Lade …</div><button class="b full" id="updGo" style="margin-top:8px">Jetzt aktualisieren</button></div>
  <h3>Daten</h3><div class="row"><a class="b sp" href="/api/backup">Backup laden</a></div><p class="mut small center" style="margin-top:20px">Filament-Station ${esc(st.version)}</p>`;
  $('#s_cam_on_print').onchange = async e => { SET = await api('/api/settings', {method: 'PUT', body: {cam_on_print: e.target.checked}}); toast('Gespeichert'); };
  $('#ss').onclick = async () => { const n = {}; for (const k of Object.keys(s)) { const e = $('#s_' + k); if (e) n[k] = e.type === 'checkbox' ? e.checked : (e.type === 'number' ? +e.value : e.value); } SET = await api('/api/settings', {method: 'PUT', body: n}); toast('Gespeichert'); };
  const drawUpd = async () => { const u = await api('/api/update').catch(() => null), el = $('#upd'); if (!el || !u) return; el.textContent = `Installiert: Bau ${u.build}. ${u.message}${u.time ? ' (' + dt(u.time) + ')' : ''}`; };
  drawUpd();
  $('#updGo').onclick = async () => { await api('/api/update', {method: 'POST'}); toast('Suche nach Updates …'); let n = 0; const t = setInterval(() => { drawUpd(); if (++n > 60 || !$('#upd')) clearInterval(t); }, 3000); };
  netCard();
  nightCard();
  drawCatalog();
  $('#catAdd').onclick = catalogAddSheet;
  $('#catRef').onclick = async e => { e.target.disabled = true; e.target.textContent = 'Lädt …'; try { const r = await api('/api/catalog/refresh', {method: 'POST', body: {}}); CAT = null; toast(Object.values(r).some(v => typeof v === 'string') ? 'Teilweise fehlgeschlagen, siehe Liste' : 'Katalog aktualisiert'); } catch (x) {} drawCatalog(); e.target.disabled = false; e.target.textContent = 'Alle aktualisieren'; };
  $('#addp').onclick = () => printerSheet(); $('#main').querySelectorAll('[data-p]').forEach(e => e.onclick = () => printerSheet(pr.find(x => x.id == e.dataset.p)));
}
async function nightCard() {
  const n = await api('/api/night'), c = n.config, el = $('#night'); if (!el) return;
  const names = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag'];
  const times = Array.from({length: 96}, (_, i) => String(i >> 2).padStart(2, '0') + ':' + String(i % 4 * 15).padStart(2, '0'));
  const check = (id, on, text) => `<label class="row" style="color:var(--fg);margin:0"><input type="checkbox" id="${id}" style="width:auto" ${on ? 'checked' : ''}> ${text}</label>`;
  el.innerHTML = check('ngOn', c.on, 'Nachtmodus einschalten') +
    `<label>Helligkeit nachts, %</label><input id="ngPct" type="number" value="${c.percent}"><button class="b s full" id="ngTest" style="margin-top:8px">5 Sekunden ausprobieren</button>
    <p class="mut small">Pro Tag, an dem die Nacht beginnt: „Freitag 23:00 bis 09:00“ gilt bis Samstagfrüh.</p>` +
    c.days.map((d, i) => `<div class="ngDay">${check('ngD' + i, d.on, names[i])}<input id="ngF${i}" value="${d.from}" aria-label="${names[i]} von"><span>bis</span><input id="ngT${i}" value="${d.to}" aria-label="${names[i]} bis"></div>`).join('') +
    `<button class="b s full" id="ngAll" style="margin:8px 0">Zeiten von Montag für alle Tage übernehmen</button>` +
    check('ngPrint', c.print_bright, 'Beim Druckstart 1 Minute volle Helligkeit') +
    `<button class="b p full" id="ngSave" style="margin-top:12px">Nachtmodus speichern</button>${n.error ? `<div class="warn">⚠ ${esc(n.error)}</div>` : ''}`;
  for (let i = 0; i < 7; i++) for (const k of ['ngF', 'ngT']) pickField($('#' + k + i), names[i] + (k === 'ngF' ? ' von' : ' bis'), () => times);
  $('#ngAll').onclick = () => { for (let i = 1; i < 7; i++) { $('#ngF' + i).value = $('#ngF0').value; $('#ngT' + i).value = $('#ngT0').value; } };
  $('#ngTest').onclick = async () => { const r = await api('/api/night/test', {method: 'POST', body: {percent: +$('#ngPct').value}}); if (r.error) toast(r.error); };
  $('#ngSave').onclick = async () => {
    const night = {on: $('#ngOn').checked, percent: +$('#ngPct').value, print_bright: $('#ngPrint').checked, days: c.days.map((_, i) => ({on: $('#ngD' + i).checked, from: $('#ngF' + i).value, to: $('#ngT' + i).value}))};
    await api('/api/settings', {method: 'PUT', body: {night}}); toast('Gespeichert'); nightCard();
  };
}
async function drawCatalog() {
  CAT = CAT || await api('/api/catalog');
  const rows = await api('/api/catalog/brands'), el = $('#catList'); if (!el) return;
  el.innerHTML = rows.map(b => `<div class="row" style="padding:8px 0;border-top:1px solid var(--line)"><div class="sp"><b>${esc(b.display)}</b><div class="mut small">${b.items ? fmt(b.items) + ' Einträge · ' + dt(b.updated_at) : 'noch nicht geladen'}</div>${b.error ? `<div class="warn">⚠ ${esc(b.error)}</div>` : ''}</div>${(CAT.fixed || []).includes(b.slug) ? '<span class="tag ok">eingebaut</span>' : `<button class="b s" data-u="${esc(b.slug)}">Neu laden</button><button class="b s d" data-x="${esc(b.slug)}">×</button>`}</div>`).join('') || '<div class="mut small">Noch keine Marken geladen. Der Pi holt Sunlu, Geeetech und eSun beim ersten Start automatisch, sobald er Internet hat. Oder „Marke hinzufügen“.</div>';
  el.querySelectorAll('[data-u]').forEach(b => b.onclick = async () => { b.disabled = true; b.textContent = '…'; try { await api('/api/catalog/refresh', {method: 'POST', body: {slug: b.dataset.u}}); CAT = null; toast('Aktualisiert'); } catch (x) {} drawCatalog(); });
  el.querySelectorAll('[data-x]').forEach(b => b.onclick = async () => { if (confirm('Marke aus dem Katalog entfernen? Bereits angelegte Spulen bleiben unverändert.')) { await api('/api/catalog/brands/' + b.dataset.x, {method: 'DELETE'}); CAT = null; drawCatalog(); } });
}
async function catalogAddSheet() {
  sheet('<h2>Marke hinzufügen</h2><div class="mut">Lade Markenliste …</div>');
  let list; try { list = await api('/api/catalog/available'); } catch (e) { closeSheet(); return; }
  sheet(`<h2>Marke hinzufügen</h2><input id="q" placeholder="Marke suchen …" autocomplete="off"><div id="bl" style="margin-top:10px"></div>`, () => {
    const draw = () => { const q = $('#q').value.toLowerCase(); $('#bl').innerHTML = list.filter(b => !q || b.name.toLowerCase().includes(q)).slice(0, 50).map(b => `<div class="card click" data-s="${esc(b.slug)}" data-n="${esc(b.name)}"><b>${esc(b.name)}</b></div>`).join('') || '<p class="mut center">Nichts gefunden.</p>';
      $('#bl').querySelectorAll('[data-s]').forEach(e => e.onclick = async () => { e.innerHTML = `<b>${esc(e.dataset.n)}</b> <span class="mut">lädt …</span>`; try { const r = await api('/api/catalog/brands', {method: 'POST', body: {slug: e.dataset.s, name: e.dataset.n}}); CAT = null; closeSheet(); toast(`${e.dataset.n}: ${fmt(r.items)} Einträge geladen`); drawCatalog(); } catch (x) { e.innerHTML = `<b>${esc(e.dataset.n)}</b>`; } }); };
    $('#q').oninput = draw; draw(); $('#q').focus();
  });
}
function printerSheet(p) {
  sheet(`<h2>${p ? 'Drucker bearbeiten' : 'Drucker hinzufügen'}</h2><label>Name</label><input id="n" value="${esc(p?.name || 'P1S')}">
   <div class="two"><div><label>IP-Adresse</label><input id="ip" value="${esc(p?.ip || '')}" placeholder="192.168.178.45"></div><div><label>Modell</label><input id="mo" value="${esc(p?.model || 'P1S')}"></div></div>
   <label>Seriennummer</label><input id="sn" value="${esc(p?.serial || '')}"><label>Zugangscode ${p?.access_code_set ? '(gesetzt, leer lassen = behalten)' : ''}</label><input id="ac" type="password" autocomplete="off">
   <p class="mut small">IP, Seriennummer und Zugangscode stehen am Drucker unter Einstellungen › WLAN bzw. Gerät. LAN-Modus ist nicht nötig.</p>
   <button class="b p full" id="s">Speichern</button>${p ? '<button class="b d full" id="d" style="margin-top:8px">Drucker entfernen</button>' : ''}`, () => {
    $('#s').onclick = async () => { const b = {name: $('#n').value, ip: $('#ip').value, model: $('#mo').value, serial: $('#sn').value, access_code: $('#ac').value}; p ? await api('/api/printers/' + p.id, {method: 'PUT', body: b}) : await api('/api/printers', {method: 'POST', body: b}); closeSheet(); toast('Gespeichert, verbinde …'); viewSettings(); };
    if (p) $('#d').onclick = async () => { if (confirm('Drucker entfernen? Verlauf bleibt erhalten.')) { await api('/api/printers/' + p.id, {method: 'DELETE'}); closeSheet(); viewSettings(); } };
  });
}

/* ---------------------------------------------------------------- Scanner */
async function handleCode(code) {
  const r = await api('/api/lookup?code=' + encodeURIComponent(code));
  if (r.type === 'spool') { go('weigh'); weighSheet(r.spool); }
  else if (r.type === 'ean') { go('weigh'); newSpoolSheet(true, {...(r.template || {}), ean: r.ean}); toast('Unbekannte Spule: neu anlegen'); }
  else toast('Code nicht erkannt: ' + code);
}
/* USB-Scanner tippt wie eine Tastatur */
let buf = '', last = 0;
document.addEventListener('keydown', async e => {
  if (e.target.matches('input,textarea,select')) return;
  const now = Date.now(); if (now - last > 80) buf = ''; last = now;
  if (e.key === 'Enter') { const code = buf; buf = ''; if (code.length < 3) return; handleCode(code); }
  else if (e.key.length === 1) buf += e.key;
});

/* Kamera-Scanner (iPhone/Android). Live-Kamera braucht HTTPS, sonst Foto-Aufnahme als Ausweg. Erkennung: ZXing (WebAssembly), lokal ausgeliefert. */
let scanLib = null;
const SCAN_FORMATS = ['EAN-13', 'EAN-8', 'UPC-A', 'UPC-E', 'Code128', 'Code39', 'QRCode'];
function loadScanLib() {
  if (window.ZXingWASM) return Promise.resolve();
  return scanLib || (scanLib = new Promise((ok, fail) => {
    const el = document.createElement('script'); el.src = '/static/zxing-reader.js';
    el.onload = () => {
      try { ZXingWASM.prepareZXingModule({overrides: {locateFile: (path, prefix) => path.endsWith('.wasm') ? '/static/zxing_reader.wasm' : prefix + path}}); } catch (e) {}
      ok();
    };
    el.onerror = () => { scanLib = null; fail(new Error('Scanner-Bibliothek nicht geladen')); };
    document.head.appendChild(el);
  }));
}
async function scanSheet(onCode) {
  const live = window.isSecureContext && !!navigator.mediaDevices?.getUserMedia;
  let stream = null, done = false, timer = null;
  const stop = () => { done = true; clearTimeout(timer); try { stream && stream.getTracks().forEach(t => t.stop()); } catch (e) {} };
  const finish = code => { if (done) return; stop(); closeSheet(); navigator.vibrate && navigator.vibrate(60); onCode(code); };
  const msg = t => { const m = $('#scMsg'); if (m) m.textContent = t; };
  sheet(`<div class="row"><h2 class="sp">Spule scannen</h2><button class="b s" id="scX">Abbrechen</button></div>
    ${live ? '<video id="scV" playsinline muted autoplay style="width:100%;max-height:46vh;object-fit:cover;border-radius:12px;background:#000"></video>' : ''}
    <p class="mut small" id="scMsg">${live ? 'Kamera startet …' : 'Die Live-Kamera geht nur über HTTPS. Mach stattdessen ein Foto vom Strichcode: scharf, den Code groß im Bild.'}</p>
    <label class="b p full" style="display:block;text-align:center;margin-top:8px">📷 Foto vom Code aufnehmen<input id="scFile" type="file" accept="image/*" capture="environment" style="display:none"></label>
    <div class="row" style="margin-top:12px"><input id="scMan" inputmode="numeric" placeholder="oder Nummer eintippen (EAN / FS-12)"><button class="b sp" id="scGo">OK</button></div>`, async () => {
    $('#scX').onclick = () => { stop(); closeSheet(); };
    $('#scGo').onclick = () => { const v = $('#scMan').value.trim(); if (v.length >= 3) finish(v); };
    try { await loadScanLib(); } catch (e) { msg(e.message); return; }
    const opts = {formats: SCAN_FORMATS, tryHarder: true, tryRotate: true, tryInvert: true, maxNumberOfSymbols: 1};
    $('#scFile').onchange = async e => {
      const f = e.target.files[0]; if (!f) return;
      msg('Lese Foto …');
      try {
        const bmp = await createImageBitmap(f);   // berücksichtigt die Drehung des Handyfotos
        const cv2 = document.createElement('canvas'), c2 = cv2.getContext('2d', {willReadFrequently: true});
        let r = null;
        for (const [fx, fy] of [[1, 1], [0.9, 0.6], [0.7, 0.4]]) {   // ganzes Bild, dann Mitte, dann enger
          const cw = Math.round(bmp.width * fx), ch = Math.round(bmp.height * fy), k = Math.min(1, 1600 / cw);
          cv2.width = Math.round(cw * k); cv2.height = Math.round(ch * k);
          c2.drawImage(bmp, Math.round((bmp.width - cw) / 2), Math.round((bmp.height - ch) / 2), cw, ch, 0, 0, cv2.width, cv2.height);
          r = (await ZXingWASM.readBarcodes(c2.getImageData(0, 0, cv2.width, cv2.height), opts)).find(x => x.text);
          if (r) break;
        }
        if (r) finish(r.text); else { msg('Im Foto wurde kein Code erkannt. Näher ran, besser beleuchten, nochmal versuchen oder Nummer eintippen.'); e.target.value = ''; }
      } catch (er) { msg('Foto konnte nicht gelesen werden: ' + (er.message || er)); e.target.value = ''; }
    };
    if (!live) return;
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio: false, video: {facingMode: {ideal: 'environment'}, width: {ideal: 1920}, height: {ideal: 1080}}});
    } catch (er) { msg('Kamera nicht verfügbar (' + (er.message || er) + '). In Safari die Kamera erlauben (Aa-Symbol › Webseiteneinstellungen) oder Foto aufnehmen.'); return; }
    if (done) { stop(); return; }
    const v = $('#scV'); v.srcObject = stream;
    try { await v.play(); } catch (e) {}
    try { const t = stream.getVideoTracks()[0], c = t.getCapabilities ? t.getCapabilities() : {};
      if (c.focusMode && c.focusMode.includes('continuous')) await t.applyConstraints({advanced: [{focusMode: 'continuous'}]}); } catch (e) {}
    msg('Halte den Code ruhig ins Bild, etwa 15 bis 25 cm Abstand. Erkennung läuft automatisch.');
    const cv = document.createElement('canvas'), ctx = cv.getContext('2d', {willReadFrequently: true});
    const t0 = Date.now(); let busy = false, n = 0;
    const tick = async () => {
      if (done) return;
      if (!busy && v.videoWidth) {
        busy = true;
        try {
          // mittlerer Bildbereich, höchstens 1280 px breit: schnell genug und scharf genug
          const sw = v.videoWidth, sh = v.videoHeight, cw = Math.round(sw * 0.9), ch = Math.round(sh * 0.6);
          const sx = Math.round((sw - cw) / 2), sy = Math.round((sh - ch) / 2), k = Math.min(1, 1280 / cw);
          cv.width = Math.round(cw * k); cv.height = Math.round(ch * k);
          ctx.drawImage(v, sx, sy, cw, ch, 0, 0, cv.width, cv.height);
          const r = (await ZXingWASM.readBarcodes(ctx.getImageData(0, 0, cv.width, cv.height), opts)).find(x => x.text);
          if (r) return finish(r.text);
          if (++n === 1) msg('Halte den Code ruhig ins Bild, etwa 15 bis 25 cm Abstand. Erkennung läuft automatisch.');
          if (Date.now() - t0 > 12000) msg('Noch nichts erkannt. Abstand ändern, Reflexionen vermeiden, oder unten „Foto vom Code aufnehmen“ nutzen.');
        } catch (er) { msg('Fehler bei der Erkennung: ' + (er.message || er)); }
        busy = false;
      }
      timer = setTimeout(tick, 120);
    };
    tick();
  });
}

/* ---------------------------------------------------------------- Werkstattmodus */
let idleAt = Date.now();
function wake() { idleAt = Date.now(); $('#workshop').classList.add('hidden'); }  // Waage verändert sich: Station wacht auf
['pointerdown', 'keydown', 'touchstart'].forEach(ev => document.addEventListener(ev, () => { idleAt = Date.now(); $('#workshop').classList.add('hidden'); }, {passive: true}));
setInterval(async () => {
  const min = SET.idle_workshop_min; if (!min || sessionStorage.kiosk) return;  // am Display: Standby-Uhr (kiosk.js)
  const w = $('#workshop');
  if (Date.now() - idleAt < min * 60000 || !$('#sheetBg').classList.contains('hidden')) return;
  const pr = await api('/api/printers').catch(() => []);
  const t = new Date().toLocaleTimeString('de-DE', {hour: '2-digit', minute: '2-digit'});
  w.innerHTML = `<div class="clock">${t}</div>` + pr.map(p => { const run = ['RUNNING', 'PAUSE', 'PREPARE'].includes(p.gcode_state); const col = p.trays.find(x => String(x.slot) === p.tray_now && x.ams !== 255)?.color || '#4b7bff';
    return `<div class="job"><h3>${esc(p.name)} · ${run ? esc(p.name_job) : (p.connected ? 'bereit' : 'offline')}</h3>${run ? `<div class="bar"><i style="width:${p.percent}%;background:${esc(col)}"></i></div><div class="mut" style="margin-top:8px;font-size:clamp(16px,3vw,26px)">${p.percent}% · noch ${dur(p.remaining_min / 60)}</div>` : ''}</div>`; }).join('');
  w.classList.remove('hidden');
}, 15000);

/* ---------------------------------------------------------------- Start */
(async () => {
  SET = await api('/api/settings').catch(() => ({}));
  startScale(); go('weigh');
})();

/* ---------------------------------------------------------------- Auswahlliste mit Scrollbalken */
function pickField(input, title, options) {
  input.classList.add('picker'); input.readOnly = true;
  input.onclick = () => openPicker(title, options(), input.value, v => { input.value = v; input.dispatchEvent(new Event('input')); });
}
function openPicker(title, items, current, done) {
  const box = document.createElement('div'); box.className = 'pickBg';
  box.innerHTML = `<div class="pick"><div class="row"><h2 class="sp">${esc(title)}</h2><button class="b s" data-close>Schließen</button></div>
    <input class="pickQ" placeholder="Suchen oder eigenen Namen eingeben" autocomplete="off">
    <div class="pickBody"><div class="pickList"></div><div class="pickBar"><i></i></div></div></div>`;
  document.body.appendChild(box);
  const list = box.querySelector('.pickList'), bar = box.querySelector('.pickBar'), thumb = bar.firstElementChild, q = box.querySelector('.pickQ');
  const close = () => { box.remove(); document.dispatchEvent(new Event('picker-closed')); };
  const sync = () => {
    const all = list.scrollHeight, view = list.clientHeight, h = Math.max(48, bar.clientHeight * Math.min(1, view / all));
    bar.style.visibility = all > view + 1 ? 'visible' : 'hidden';
    thumb.style.height = h + 'px';
    thumb.style.transform = `translateY(${(bar.clientHeight - h) * (list.scrollTop / Math.max(1, all - view))}px)`;
  };
  const draw = () => {
    const raw = q.value.trim(), f = raw.toLowerCase();
    const hits = items.filter(x => !f || x.toLowerCase().includes(f));
    if (raw && !items.some(x => x.toLowerCase() === f)) hits.push(raw);
    list.innerHTML = hits.map(x => `<button class="pickItem ${x === current ? 'act' : ''}" data-v="${esc(x)}">${items.includes(x) ? esc(x) : 'Übernehmen: ' + esc(x)}</button>`).join('');
    list.querySelectorAll('[data-v]').forEach(b => b.onclick = () => { close(); done(b.dataset.v); });
    list.scrollTop = 0; sync();
  };
  const drag = e => {
    const r = bar.getBoundingClientRect(), h = thumb.offsetHeight;
    list.scrollTop = Math.min(1, Math.max(0, (e.clientY - r.top - h / 2) / Math.max(1, r.height - h))) * (list.scrollHeight - list.clientHeight);
  };
  bar.onpointerdown = e => { bar.setPointerCapture(e.pointerId); drag(e); bar.onpointermove = drag; };
  bar.onpointerup = bar.onpointercancel = () => { bar.onpointermove = null; };
  list.onscroll = sync; q.oninput = draw;
  box.querySelector('[data-close]').onclick = close;
  box.onclick = e => { if (e.target === box) close(); };
  draw();
}

/* ---------------------------------------------------------------- WLAN und SSH (nur am Display) */
async function netCard() {
  const el = $('#net'); let n = await api('/api/net').catch(() => null);
  if (!el || !n) return;
  if (!n.local) { el.innerHTML = '<div class="mut small">WLAN und SSH lassen sich nur direkt am Display der Station ändern.</div>'; return; }
  el.innerHTML = `<div id="nStat" class="small"></div>
    <label>WLAN</label><input id="nSsid" class="picker" readonly placeholder="Antippen zum Wählen" value="${esc(n.wifi)}">
    <label>WLAN-Passwort</label><input id="nPw" type="password" autocomplete="off">
    <button class="b full" id="nWifi" style="margin-top:8px">WLAN verbinden</button>
    <label style="margin-top:14px">SSH-Passwort (Benutzer "station", mindestens 8 Zeichen)</label><input id="nSshPw" type="password" autocomplete="new-password">
    <div class="row" style="margin-top:8px"><button class="b sp" id="nOn">SSH einschalten</button><button class="b" id="nOff">SSH ausschalten</button></div>
    <label class="small"><input type="checkbox" id="nShow"> Passwörter anzeigen</label>`;
  const stat = () => { $('#nStat').textContent = `WLAN: ${n.wifi || 'nicht verbunden'} · IP: ${n.ip || 'keine'} · SSH: ${n.ssh ? 'an' : 'aus'}${n.message ? ' · ' + n.message : ''}`; };
  stat();
  pickField($('#nSsid'), 'WLAN', () => n.networks);
  $('#nShow').onchange = e => ['#nPw', '#nSshPw'].forEach(s => { $(s).type = e.target.checked ? 'text' : 'password'; });
  const send = async body => {
    try { await api('/api/net', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}); }
    catch (e) { return toast(e.message, 4000); }
    toast('Wird geändert …'); $('#nPw').value = $('#nSshPw').value = '';
    for (let i = 0; i < 40; i++) {
      await new Promise(r => setTimeout(r, 2000));
      if (!$('#nStat')) return;
      n = await api('/api/net').catch(() => n); stat();
      if (!n.busy && i > 1) { toast(n.message, 4000); return; }
    }
  };
  $('#nWifi').onclick = () => send({action: 'wifi', ssid: $('#nSsid').value, password: $('#nPw').value});
  $('#nOn').onclick = () => send({action: 'ssh_on', password: $('#nSshPw').value});
  $('#nOff').onclick = () => send({action: 'ssh_off'});
}
