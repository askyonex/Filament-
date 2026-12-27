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
    if (sym) return [[...'!"#$%&/()='], [...'+-*_.:,;?@'], [...'<>[]{}|~^\\'], ['ABC', "'", '€', '°', '⌫'], ['Leer', 'Fertig']];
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
})();
