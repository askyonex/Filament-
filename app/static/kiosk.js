/* Nur am eingebauten Display (?kiosk=1): Bildschirmtastatur und keine neuen Fenster. */
(() => {
  if (new URLSearchParams(location.search).has('kiosk')) sessionStorage.kiosk = '1';
  if (!sessionStorage.kiosk) return;
  const hint = () => toast('Etiketten bitte am Handy oder Rechner öffnen: http://filament.local:8090', 4500);
  window.open = () => { hint(); return null; };
  document.addEventListener('click', e => { const a = e.target.closest('a[target=_blank], a[href="/api/backup"]'); if (a) { e.preventDefault(); hint(); } }, true);

  let box = null, field = null, buf = '', shift = false, sym = false;
  const usable = el => el && el.matches('input:not([type=checkbox]):not([type=color]):not([type=date]):not([type=file]), textarea') && !el.readOnly;
  const rows = () => {
    if (field.type === 'number') return [['1', '2', '3'], ['4', '5', '6'], ['7', '8', '9'], [',', '0', '⌫'], ['-', 'Fertig']];
    if (sym) return [[...'!"#$%&/()='], [...'+-*_.:,;?@'], [...'<>[]{}|~^\\`'], ['ABC', "'", '€', '°', '⌫'], ['Leer', 'Fertig']];
    const r = ['1234567890', 'qwertzuiopü', 'asdfghjklöä', 'yxcvbnmß'].map(x => [...x].map(c => shift && c !== 'ß' ? c.toUpperCase() : c));
    r[3] = ['⇧', ...r[3], '⌫'];
    r.push(['#+=', '.', '-', 'Leer', '_', '@', 'Fertig']);
    return r;
  };
  const show = () => { box.querySelector('bdi').textContent = field.type === 'password' ? '•'.repeat(buf.length) : buf; };
  const write = () => {
    // Zahlenfelder nehmen "12." nicht an, deshalb erst bei vollständiger Zahl übernehmen
    if (field.type === 'number') { const v = buf.replace(',', '.'); if (v && !/^-?\d+(\.\d+)?$/.test(v)) return show(); field.value = v; }
    else field.value = buf;
    field.dispatchEvent(new Event('input', {bubbles: true})); show();
  };
  const hide = () => { if (!box) return; box.remove(); box = null; document.body.classList.remove('osk-open'); field && field.blur(); field = null; };
  const render = () => {
    box.innerHTML = '<div class="prev"><bdi></bdi></div>' + rows().map(r => '<div class="kr">' + r.map(k =>
      `<button data-k="${esc(k)}" class="${k === 'Leer' ? 'w5' : k === 'Fertig' ? 'w2' : ''} ${k === '⇧' && shift ? 'on' : ''}">${k === 'Leer' ? '␣' : esc(k)}</button>`).join('') + '</div>').join('');
    show();
  };
  const press = k => {
    if (k === 'Fertig') { field.dispatchEvent(new Event('change', {bubbles: true})); return hide(); }
    if (k === '⇧') { shift = !shift; return render(); }
    if (k === '#+=' || k === 'ABC') { sym = !sym; return render(); }
    buf = k === '⌫' ? buf.slice(0, -1) : buf + (k === 'Leer' ? ' ' : k);
    write();
    if (shift && k !== '⌫') { shift = false; render(); }
  };
  const open = el => {
    field = el; buf = el.value; shift = false; sym = false;
    if (!box) {
      box = document.createElement('div'); box.className = 'osk';
      box.addEventListener('pointerdown', e => { e.preventDefault(); e.stopPropagation(); const b = e.target.closest('[data-k]'); if (b) press(b.dataset.k); });
      box.addEventListener('click', e => e.stopPropagation());
      document.body.appendChild(box); document.body.classList.add('osk-open');
    }
    render();
    setTimeout(() => field && field.scrollIntoView({block: 'center'}), 50);
  };
  document.addEventListener('focusin', e => { if (usable(e.target)) open(e.target); });
  document.addEventListener('pointerdown', e => { if (box && !box.contains(e.target) && !usable(e.target)) setTimeout(hide, 250); }, true);
  document.addEventListener('picker-closed', hide);

  /* ---- Wischen: Der Touch kommt als Maus an, deshalb hier selbst scrollen ---- */
  let drag = null, dragged = false;
  const scroller = el => { for (; el && el !== document.body; el = el.parentElement) if (el.scrollHeight > el.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(el).overflowY)) return el; return document.scrollingElement; };
  document.addEventListener('pointerdown', e => {
    dragged = false;
    drag = e.target.closest('input, textarea, select, .osk, .pickBar') ? null : {y: e.clientY, el: scroller(e.target), top: null};
  }, true);
  document.addEventListener('pointermove', e => {
    if (!drag || !e.buttons) return;
    if (drag.top === null) { if (Math.abs(e.clientY - drag.y) < 10) return; drag.top = drag.el.scrollTop; drag.y = e.clientY; dragged = true; }
    drag.el.scrollTop = drag.top - (e.clientY - drag.y);
  }, true);
  document.addEventListener('pointerup', () => { drag = null; }, true);
  document.addEventListener('click', e => { if (dragged) { dragged = false; e.preventDefault(); e.stopImmediatePropagation(); } }, true);
  document.addEventListener('selectstart', e => { if (!e.target.closest || !e.target.closest('input, textarea')) e.preventDefault(); });

  /* ---- Standby: nur Uhr, wenn der Drucker 10 Minuten nichts tut ---- */
  const IDLE_MS = (+new URLSearchParams(location.search).get('standby') || 600) * 1000;
  const clock = document.createElement('div');
  clock.className = 'standby hidden';
  clock.innerHTML = '<div class="t"></div><div class="d"></div>';
  document.body.appendChild(clock);
  let last = Date.now(), weight = null, running = false;
  const asleep = () => !clock.classList.contains('hidden');
  const wake = () => { last = Date.now(); clock.classList.add('hidden'); };
  const tickClock = () => {
    const n = new Date();
    clock.firstChild.textContent = n.toLocaleTimeString('de-DE', {hour: '2-digit', minute: '2-digit'});
    clock.lastChild.textContent = n.toLocaleDateString('de-DE', {weekday: 'long', day: 'numeric', month: 'long'});
  };
  // Das erste Antippen weckt nur und löst nichts darunter aus
  clock.addEventListener('pointerdown', e => { e.preventDefault(); e.stopPropagation(); });
  clock.addEventListener('click', e => { e.stopPropagation(); wake(); });
  document.addEventListener('pointerdown', () => { if (!asleep()) last = Date.now(); }, true);
  const poll = async () => {
    try {
      const [pr, st] = await Promise.all([fetch('/api/printers').then(r => r.json()), fetch('/api/scale').then(r => r.json())]);
      const run = pr.some(p => p.connected && ['RUNNING', 'PAUSE', 'PREPARE'].includes(p.gcode_state));
      if (run && !running) wake();             // Druckstart weckt
      if (run) last = Date.now();
      running = run;
      if (st.state === 'on' && st.weight_g != null) {
        if (weight !== null && Math.abs(st.weight_g - weight) > 5) wake();   // Spule auf die Waage gelegt
        weight = st.weight_g;
      }
    } catch (e) {}
  };
  setInterval(poll, 3000);
  setInterval(() => {
    if (!asleep() && !running && Date.now() - last >= IDLE_MS) { hide(); clock.classList.remove('hidden'); }
    if (asleep()) tickClock();
  }, 1000);
})();
