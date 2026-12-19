/* Painel de chat da IA: abre/fecha a gaveta, envia por fetch e recarrega o painel quando a IA mexe na agenda. */
(() => {
  const gaveta = document.getElementById('ia');
  const botao = document.getElementById('ia-abrir');
  if (!gaveta || !botao) return;
  let carregada = false;

  const rolar = () => { const l = document.getElementById('ia-msgs'); if (l) l.scrollTop = l.scrollHeight; };

  async function carregar(url, opcoes) {
    let r;
    try {
      r = await fetch(url, { credentials: 'same-origin', headers: { 'X-HUD': '1' }, ...opcoes });
    } catch (e) {
      gaveta.insertAdjacentHTML('beforeend', '<p class="banner banner-erro" role="alert">Sem conexão com o servidor.</p>');
      return false;
    }
    if (r.redirected || r.status === 403 || (!r.ok && r.status !== 422)) { window.location.reload(); return false; }
    gaveta.innerHTML = await r.text();
    garantirAlcas();
    carregada = true;
    rolar();
    const campo = gaveta.querySelector('textarea');
    if (campo) campo.focus();
    if (r.headers.get('X-Painel-Mudou') && window.hudRecarregarPainel) window.hudRecarregarPainel(gaveta.dataset.painelUrl);
    return true;
  }

  /* ---- janela flutuante: arrasta pelo cabeçalho; lembra onde você a deixou ---- */
  const CHAVE_POS = 'zak-janela';
  function posicionar(x, y) {
    const x2 = Math.min(Math.max(8, x), Math.max(window.innerWidth - gaveta.offsetWidth - 8, 8));
    const y2 = Math.min(Math.max(8, y), Math.max(window.innerHeight - gaveta.offsetHeight - 8, 8));
    gaveta.style.left = `${x2}px`;
    gaveta.style.top = `${y2}px`;
    gaveta.style.right = 'auto';
    gaveta.style.bottom = 'auto';
  }
  function restaurarPosicao() {
    try {
      const p = JSON.parse(localStorage.getItem(CHAVE_POS) || 'null');
      if (p && Number.isFinite(p.x) && Number.isFinite(p.y)) posicionar(p.x, p.y);
    } catch (e) { /* sem armazenamento: usa a posição padrão */ }
  }
  let arrastoJanela = null;
  gaveta.addEventListener('pointerdown', (e) => {
    const cab = e.target.closest('.ia-cab');
    if (!cab || e.target.closest('button, form, a, input, textarea') || e.button !== 0) return;
    const r = gaveta.getBoundingClientRect();
    arrastoJanela = { id: e.pointerId, dx: e.clientX - r.left, dy: e.clientY - r.top, cab };
    cab.setPointerCapture(e.pointerId);
  });
  gaveta.addEventListener('pointermove', (e) => {
    if (arrastoJanela && e.pointerId === arrastoJanela.id) posicionar(e.clientX - arrastoJanela.dx, e.clientY - arrastoJanela.dy);
  });
  function soltarJanela(e) {
    if (!arrastoJanela || e.pointerId !== arrastoJanela.id) return;
    arrastoJanela = null;
    try {
      const r = gaveta.getBoundingClientRect();
      localStorage.setItem(CHAVE_POS, JSON.stringify({ x: r.left, y: r.top }));
    } catch (err) { /* ok */ }
  }
  gaveta.addEventListener('pointerup', soltarJanela);
  gaveta.addEventListener('pointercancel', soltarJanela);
  window.addEventListener('resize', () => {
    if (!gaveta.hidden && gaveta.style.left) posicionar(Number.parseFloat(gaveta.style.left), Number.parseFloat(gaveta.style.top));
  });

  /* ---- redimensionar: alças nas 8 bordas/cantos; lembra o tamanho ---- */
  const CHAVE_TAM = 'zak-tamanho';
  const MIN_L = 300, MIN_A = 360;
  const DIRS = ['n', 's', 'e', 'w', 'nw', 'ne', 'sw', 'se'];
  function garantirAlcas() {   // o painel inteiro é recarregado por innerHTML, então as alças são recriadas
    if (gaveta.querySelector('.ia-alca')) return;
    DIRS.forEach((d) => {
      const a = document.createElement('span');
      a.className = 'ia-alca';
      a.dataset.dir = d;
      a.setAttribute('aria-hidden', 'true');
      gaveta.append(a);
    });
  }
  function aplicarTamanho(l, a) {
    const L = Math.min(Math.max(l, MIN_L), window.innerWidth - 16);
    const A = Math.min(Math.max(a, MIN_A), window.innerHeight - 16);
    gaveta.style.width = `${L}px`;
    gaveta.style.height = `${A}px`;
  }
  function restaurarTamanho() {
    try {
      const t = JSON.parse(localStorage.getItem(CHAVE_TAM) || 'null');
      if (t && Number.isFinite(t.l) && Number.isFinite(t.a)) aplicarTamanho(t.l, t.a);
    } catch (e) { /* sem armazenamento: tamanho padrão */ }
  }
  let redim = null;
  gaveta.addEventListener('pointerdown', (e) => {
    const alca = e.target.closest('.ia-alca');
    if (!alca || e.button !== 0) return;
    e.preventDefault();
    const r = gaveta.getBoundingClientRect();
    redim = { id: e.pointerId, dir: alca.dataset.dir, x: e.clientX, y: e.clientY, r, alca };
    alca.setPointerCapture(e.pointerId);
    gaveta.classList.add('redimensionando');
  });
  gaveta.addEventListener('pointermove', (e) => {
    if (!redim || e.pointerId !== redim.id) return;
    const { dir, r } = redim;
    const dx = e.clientX - redim.x, dy = e.clientY - redim.y;
    let L = r.width, A = r.height;
    if (dir.includes('e')) L = r.width + dx;
    if (dir.includes('w')) L = r.width - dx;
    if (dir.includes('s')) A = r.height + dy;
    if (dir.includes('n')) A = r.height - dy;
    L = Math.min(Math.max(L, MIN_L), window.innerWidth - 16);
    A = Math.min(Math.max(A, MIN_A), window.innerHeight - 16);
    // o lado oposto ao que você puxa fica parado
    const esq = dir.includes('w') ? r.right - L : r.left;
    const topo = dir.includes('n') ? r.bottom - A : r.top;
    gaveta.style.width = `${L}px`;
    gaveta.style.height = `${A}px`;
    posicionar(esq, topo);
  });
  function soltarRedim(e) {
    if (!redim || e.pointerId !== redim.id) return;
    redim = null;
    gaveta.classList.remove('redimensionando');
    try {
      const r = gaveta.getBoundingClientRect();
      localStorage.setItem(CHAVE_TAM, JSON.stringify({ l: r.width, a: r.height }));
      localStorage.setItem(CHAVE_POS, JSON.stringify({ x: r.left, y: r.top }));
    } catch (err) { /* ok */ }
  }
  gaveta.addEventListener('pointerup', soltarRedim);
  gaveta.addEventListener('pointercancel', soltarRedim);

  function abrir() {
    gaveta.hidden = false;
    garantirAlcas();
    restaurarTamanho();
    restaurarPosicao();
    if (!gaveta.style.left) { const r = gaveta.getBoundingClientRect(); posicionar(r.left, r.top); }
    botao.setAttribute('aria-expanded', 'true');
    document.body.classList.add('ia-aberta');
    if (!carregada) carregar(botao.dataset.iaUrl); else gaveta.querySelector('textarea')?.focus();
  }
  function fechar() {
    gaveta.hidden = true;
    botao.setAttribute('aria-expanded', 'false');
    document.body.classList.remove('ia-aberta');
    botao.focus();
  }

  botao.addEventListener('click', () => (gaveta.hidden ? abrir() : fechar()));
  gaveta.addEventListener('click', (e) => { if (e.target.closest('[data-ia-fechar]')) fechar(); });

  gaveta.addEventListener('submit', async (e) => {
    const form = e.target.closest('form[data-ia]');
    if (!form || form.classList.contains('enviando')) return;
    e.preventDefault();
    const dados = new FormData(form);
    if (e.submitter && e.submitter.name) dados.set(e.submitter.name, e.submitter.value);
    form.classList.add('enviando');
    form.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    const msgs = document.getElementById('ia-msgs');
    const texto = dados.get('texto');
    const campo = form.querySelector('textarea');
    if (campo) campo.value = '';   // já foi lido acima: limpa na hora, não só quando a resposta chega
    if (msgs && texto) {
      const eu = document.createElement('li');
      eu.className = 'ia-msg ia-user';
      eu.textContent = texto; // textContent: nada do que você digita vira HTML
      const espera = document.createElement('li');
      espera.className = 'ia-pensando';
      espera.textContent = 'pensando…';
      msgs.append(eu, espera);
    }
    rolar();
    const ok = await carregar(form.action, { method: 'POST', body: dados });
    if (!ok && texto) {   // falhou a rede: devolve o texto para não perder o que foi digitado
      form.classList.remove('enviando');
      form.querySelectorAll('button').forEach((b) => { b.disabled = false; });
      const c = form.querySelector('textarea');
      if (c && !c.value) c.value = texto;
      document.querySelector('#ia-msgs .ia-pensando')?.remove();
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !gaveta.hidden && gaveta.contains(document.activeElement)) { fechar(); return; }
    const emCampo = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '');
    if (e.key === '/' && !emCampo && !e.ctrlKey && !e.metaKey) { e.preventDefault(); if (gaveta.hidden) abrir(); else gaveta.querySelector('textarea')?.focus(); }
  });
  gaveta.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && e.target.matches('textarea')) { e.preventDefault(); e.target.form.requestSubmit(); }
  });
})();
