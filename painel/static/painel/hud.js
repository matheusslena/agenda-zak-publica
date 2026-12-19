(() => {
  'use strict';

  const painel = document.getElementById('painel');
  const relogio = document.getElementById('relogio');

  if (relogio) {
    const atualizar = () => {
      relogio.textContent = new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
    };
    atualizar();
    setInterval(atualizar, 15000);
  }

  /* ---------------------------------------- avisos temporários (somem sozinhos) */
  // Qualquer .banner (erro de senha, "tarefa criada", falha de rede...) some depois de alguns segundos;
  // um clique fecha na hora. Vale também para os que chegam depois, via fetch.
  function sumirAviso(el) {
    if (!el.isConnected || el.classList.contains('saindo-aviso')) return;
    el.classList.add('saindo-aviso');
    setTimeout(() => el.remove(), 350);
  }
  function programarAviso(el) {
    if (el.dataset.programado) return;
    el.dataset.programado = '1';
    el.title = 'Clique para fechar';
    el.addEventListener('click', () => sumirAviso(el));
    setTimeout(() => sumirAviso(el), el.classList.contains('banner-erro') ? 7000 : 4500);
  }
  document.querySelectorAll('.banner').forEach(programarAviso);
  new MutationObserver((lista) => {
    lista.forEach((m) => m.addedNodes.forEach((n) => {
      if (n.nodeType !== 1) return;
      if (n.matches('.banner')) programarAviso(n);
      n.querySelectorAll && n.querySelectorAll('.banner').forEach(programarAviso);
    }));
  }).observe(document.body, { childList: true, subtree: true });

  const seletorDia = document.getElementById('seletor-dia');
  if (seletorDia) {
    seletorDia.addEventListener('change', () => {
      if (seletorDia.value) window.location.search = `?data=${seletorDia.value}`;
    });
  }

  // A animação de entrada do anel só deve rodar uma vez, não a cada ação do usuário.
  setTimeout(() => document.body.classList.remove('boot'), 1600);

  if (!painel) return;

  const LIMITE_Y = 6000;
  const mesa = () => document.getElementById('mesa');
  const gaveta = () => document.getElementById('gaveta');
  const estreita = () => window.matchMedia('(max-width: 700px)').matches;

  let foco = null; // chave ("t12") da tarefa aberta na gaveta
  let camada = 10; // z-index crescente: o último cartão tocado fica por cima
  let arrasto = null;
  const salvamentos = new Map(); // cartões movidos pelo teclado, com debounce

  /* ------------------------------------------------------------ avisos */

  function mostrarErro(texto) {
    const p = document.createElement('p');
    p.className = 'banner banner-erro';
    p.setAttribute('role', 'alert');
    p.textContent = texto;
    painel.prepend(p);
  }

  /* ------------------------------------------------------------- gaveta */

  // Gaveta de status (canto inferior esquerdo): recolhida por padrão; lembra a escolha entre recargas.
  let radarAberto = false;
  try { radarAberto = localStorage.getItem('hud-radar') === '1'; } catch (e) { /* sem storage */ }
  function aplicarRadar() {
    const r = document.querySelector('.radar');
    if (!r) return;
    r.classList.toggle('radar--aberto', radarAberto);
    const b = r.querySelector('[data-radar]');
    if (b) b.setAttribute('aria-expanded', radarAberto ? 'true' : 'false');
  }
  document.addEventListener('click', (e) => {
    if (!e.target.closest || !e.target.closest('[data-radar]')) return;
    radarAberto = !radarAberto;
    try { localStorage.setItem('hud-radar', radarAberto ? '1' : '0'); } catch (err) { /* ok */ }
    aplicarRadar();
  });

  // Texto de item do checklist: Enter ou sair do campo salva (só se mudou).
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && e.target.matches && e.target.matches('[data-item-texto]')) {
      e.preventDefault();
      if (e.target.defaultValue === e.target.value) e.target.blur();
      else { e.target.form.dataset.enviando = '1'; e.target.form.requestSubmit(); }
    }
  });
  document.addEventListener('focusout', (e) => {
    const c = e.target;
    if (c.matches && c.matches('[data-item-texto]') && c.value !== c.defaultValue && c.value.trim() && c.form && !c.form.dataset.enviando) {
      c.form.dataset.enviando = '1';
      c.form.requestSubmit();
    }
  });

  // Usado pelos avisos do Zak: abre a gaveta da tarefa se o cartão estiver na tela.
  window.hudAbrir = (pk) => {
    const m = mesa();
    if (!m || !m.querySelector(`.cartao[data-key="t${pk}"]`)) return false;
    abrirFoco(`t${pk}`);
    return true;
  };

  function aplicarFoco() {
    const g = gaveta();
    if (!g) return;
    let achou = false;
    g.querySelectorAll('.gaveta-item').forEach((item) => {
      const ativo = item.dataset.key === foco;
      item.hidden = !ativo;
      achou = achou || ativo;
    });
    g.hidden = !achou;
    painel.querySelectorAll('.cartao').forEach((c) => {
      c.classList.toggle('selecionado', achou && c.dataset.key === foco);
    });
    if (!achou) foco = null;
  }

  function abrirFoco(chave) {
    const g = gaveta();
    if (!g) return;
    const jaAberta = !g.hidden;
    foco = chave;
    aplicarFoco();
    if (!jaAberta && !g.hidden) {
      g.classList.add('entrando');
      g.addEventListener('animationend', () => g.classList.remove('entrando'), { once: true });
    }
    g.focus();
  }

  function fecharFoco() {
    const anterior = foco;
    foco = null;
    aplicarFoco();
    const alca = painel.querySelector(`.cartao[data-key="${anterior}"] .cartao-alca`);
    if (alca) alca.focus();
  }

  /* ------------------------------------------------------ posição/mesa */
  // Coordenadas guardadas são do CENTRO do cartão relativas ao centro do núcleo:
  // assim o layout independe da largura da tela.

  const RAIO_NUCLEO = 76;

  function minimoNY() { return Number(mesa().dataset.nucleoY) || 0; }
  // Y atual do núcleo: o centro da janela, nunca acima do mínimo que o servidor calculou.
  function nucleoY() { return Number.parseFloat(mesa().style.getPropertyValue('--ny')) || minimoNY(); }

  function ajustarLayout() {
    const m = mesa();
    if (!m || estreita()) return;
    const r = m.closest('.mesa-rolagem');
    const minimo = minimoNY();
    if (!m.dataset.alturaBase) m.dataset.alturaBase = String(Number.parseFloat(m.style.height) || 0);
    const ny = Math.max(minimo, Math.round(r.clientHeight / 2));
    m.style.setProperty('--ny', `${ny}px`);
    let fundo = 0;
    m.querySelectorAll('.cartao').forEach((c) => { fundo = Math.max(fundo, c.offsetTop + c.offsetHeight + 80); });
    m.style.height = `${Math.max(Number(m.dataset.alturaBase) + ny - minimo, fundo)}px`;
  }

  function relativa(cartao) {
    const m = mesa();
    return [
      Math.round(cartao.offsetLeft + cartao.offsetWidth / 2 - m.clientWidth / 2),
      Math.round(cartao.offsetTop + cartao.offsetHeight / 2 - nucleoY()),
    ];
  }

  function colocar(cartao, x, y) {
    cartao.style.left = `calc(50% + ${Math.round(x - cartao.offsetWidth / 2)}px)`;
    cartao.style.top = `calc(var(--ny) + ${Math.round(y - cartao.offsetHeight / 2)}px)`;
  }

  // Mantém o cartão dentro da mesa (nunca acima do topo nem fora dos lados).
  function limitar(cartao, x, y) {
    const m = mesa();
    const w = cartao.offsetWidth;
    const h = cartao.offsetHeight;
    const maxX = Math.max(m.clientWidth / 2 - w / 2, 0);
    const minY = -nucleoY() + h / 2 + 76; // abaixo do cabeçalho flutuante
    return [
      Math.min(Math.max(x, -maxX), maxX),
      Math.min(Math.max(y, minY), LIMITE_Y),
    ];
  }

  function crescerMesa(cartao) {
    const m = mesa();
    const preciso = cartao.offsetTop + cartao.offsetHeight + 80;
    if (preciso > m.offsetHeight) m.style.height = `${preciso}px`;
  }

  /* -------------------------------------------------------- sinapses */

  // Ponto onde o raio que sai do centro do retângulo em direção a (px,py) cruza a borda.
  function naBorda(cx, cy, meioW, meioH, px, py) {
    const dx = px - cx;
    const dy = py - cy;
    if (dx === 0 && dy === 0) return [cx, cy];
    const t = Math.min(
      dx === 0 ? Infinity : meioW / Math.abs(dx),
      dy === 0 ? Infinity : meioH / Math.abs(dy),
    );
    return [cx + dx * t, cy + dy * t];
  }

  // Curva quadrática com leve arco, para parecer fibra e não régua.
  function curva(x1, y1, x2, y2, arco = 0.12) {
    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2;
    const cx = mx - (y2 - y1) * arco;
    const cy = my + (x2 - x1) * arco;
    return `M${x1.toFixed(1)},${y1.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}`;
  }

  // Deslocamento atual da "vida" de cada cartão (as sinapses seguem o cartão onde ele está de fato).
  const deriva = new WeakMap(); // cartão -> { dx, dy, peso }

  function caixa(c) {
    const w = c.offsetWidth;
    const h = c.offsetHeight;
    const d = deriva.get(c);
    return { x: c.offsetLeft + w / 2 + (d ? d.dx : 0), y: c.offsetTop + h / 2 + (d ? d.dy : 0), mw: w / 2, mh: h / 2 };
  }

  function desenharSinapses() {
    const m = mesa();
    if (!m || estreita()) return;
    const svg = m.querySelector('.sinapses');
    if (!svg) return;
    const ox = m.clientWidth / 2;
    const oy = nucleoY();
    const caixas = new Map();
    m.querySelectorAll('.cartao').forEach((c) => caixas.set(c.dataset.key, caixa(c)));

    svg.querySelectorAll('[data-card]').forEach((el) => {
      const b = caixas.get(el.dataset.card);
      if (!b) return;
      const [ex, ey] = naBorda(b.x, b.y, b.mw, b.mh, ox, oy);
      const d = Math.hypot(b.x - ox, b.y - oy) || 1;
      const sx = ox + ((b.x - ox) / d) * RAIO_NUCLEO;
      const sy = oy + ((b.y - oy) / d) * RAIO_NUCLEO;
      el.setAttribute('d', curva(sx, sy, ex, ey));
    });
    svg.querySelectorAll('[data-terminal]').forEach((el) => {
      const b = caixas.get(el.dataset.terminal);
      if (!b) return;
      const [ex, ey] = naBorda(b.x, b.y, b.mw, b.mh, ox, oy);
      el.setAttribute('cx', ex.toFixed(1));
      el.setAttribute('cy', ey.toFixed(1));
    });
    svg.querySelectorAll('[data-a]').forEach((el) => {
      const a = caixas.get(el.dataset.a);
      const b = caixas.get(el.dataset.b);
      if (!a || !b) return;
      const [x1, y1] = naBorda(a.x, a.y, a.mw, a.mh, b.x, b.y);
      const [x2, y2] = naBorda(b.x, b.y, b.mw, b.mh, a.x, a.y);
      el.setAttribute('d', curva(x1, y1, x2, y2, 0.2));
    });
  }

  // Mesas mais largas que a tela abrem com o núcleo centralizado, não com o canto esquerdo.
  function centralizar() {
    const r = document.querySelector('.mesa-rolagem');
    if (r) r.scrollLeft = Math.max((r.scrollWidth - r.clientWidth) / 2, 0);
  }

  let quadro = 0;
  function agendarSinapses() {
    if (quadro) return;
    quadro = requestAnimationFrame(() => {
      quadro = 0;
      desenharSinapses();
    });
  }

  async function salvarPosicao(cartao, anterior) {
    const dados = new FormData();
    const [x, y] = relativa(cartao);
    dados.set('x', x);
    dados.set('y', y);
    dados.set('csrfmiddlewaretoken', mesa().querySelector('[name=csrfmiddlewaretoken]').value);
    try {
      const resposta = await fetch(cartao.dataset.posicaoUrl, {
        method: 'POST',
        body: dados,
        headers: { 'X-HUD': '1' },
        credentials: 'same-origin',
      });
      if (resposta.redirected || resposta.status === 403) {
        window.location.reload(); // agenda trancada: volta para a tela da senha
        return;
      }
      if (resposta.status !== 204) throw new Error(`status ${resposta.status}`);
    } catch (erro) {
      colocar(cartao, anterior.x, anterior.y);
      agendarSinapses();
      mostrarErro('Não consegui salvar a posição do cartão. Tente de novo.');
    }
  }

  /* ------------------------------------------------------------ mesclar */

  const tituloDe = (cartao) => cartao.querySelector('.cartao-titulo').textContent.trim();

  function cartaoSob(x, y, ignorar) {
    return document.elementsFromPoint(x, y).map((el) => el.closest('.cartao')).find((c) => c && c !== ignorar) || null;
  }

  const CARTAO_H = 184;

  // POST sem formulário na tela: monta um <form> solto só para reaproveitar o fluxo de `enviar`.
  function enviarCampos(url, campos) {
    const f = document.createElement('form');
    f.action = url;
    const todos = { csrfmiddlewaretoken: mesa().querySelector('[name=csrfmiddlewaretoken]').value, ...campos };
    Object.entries(todos).forEach(([nome, valor]) => {
      const i = document.createElement('input');
      i.type = 'hidden'; i.name = nome; i.value = valor;
      f.append(i);
    });
    return enviar(f);
  }

  // Soltar sobre outro cartão funde as duas tarefas, sem confirmação (dá para separar depois).
  async function mesclarArrasto(a, alvo) {
    a.cartao.classList.add('fundindo');
    const ok = await enviarCampos(a.cartao.dataset.mesclarUrl, { alvo: alvo.dataset.key.slice(1) });
    if (!ok && a.cartao.isConnected) {
      a.cartao.classList.remove('fundindo');
      colocar(a.cartao, a.rx, a.ry);
      agendarSinapses();
    }
  }

  /* ----------------------------- etiquetas fundidas: arrastar para fora separa */

  let etiqueta = null;

  painel.addEventListener('pointerdown', (e) => {
    const li = e.target.closest('.fundida');
    if (!li || e.button !== 0 || estreita()) return;
    li.setPointerCapture(e.pointerId);
    etiqueta = { li, id: e.pointerId, x0: e.clientX, y0: e.clientY, moveu: false, fantasma: null };
  });

  painel.addEventListener('pointermove', (e) => {
    if (!etiqueta || e.pointerId !== etiqueta.id) return;
    if (!etiqueta.moveu) {
      if (Math.hypot(e.clientX - etiqueta.x0, e.clientY - etiqueta.y0) < 4) return;
      etiqueta.moveu = true;
      const g = document.createElement('div');
      g.className = 'fantasma';
      g.textContent = etiqueta.li.textContent.trim();
      document.body.append(g);
      etiqueta.fantasma = g;
      etiqueta.li.classList.add('saindo');
    }
    etiqueta.fantasma.style.transform = `translate(${e.clientX + 10}px, ${e.clientY + 10}px)`;
  });

  function soltarEtiqueta(e) {
    if (!etiqueta || e.pointerId !== etiqueta.id) return;
    const t = etiqueta;
    etiqueta = null;
    if (t.fantasma) t.fantasma.remove();
    t.li.classList.remove('saindo');
    if (t.li.hasPointerCapture(e.pointerId)) t.li.releasePointerCapture(e.pointerId);
    if (!t.moveu || e.type === 'pointercancel') return;
    // Soltou em cima de algum cartão (inclusive o de origem): continua fundida. Fora de todos: separa.
    if (cartaoSob(e.clientX, e.clientY, null)) return;
    const m = mesa();
    const r = m.getBoundingClientRect();
    const maxX = Math.max(m.clientWidth / 2 - 136, 0);
    const x = Math.min(Math.max(e.clientX - r.left - m.clientWidth / 2, -maxX), maxX);
    const y = Math.max(e.clientY - r.top - nucleoY(), -nucleoY() + 76 + CARTAO_H / 2);
    enviarCampos(t.li.dataset.separarUrl, { x: Math.round(x), y: Math.round(y) });
  }
  painel.addEventListener('pointerup', soltarEtiqueta);
  painel.addEventListener('pointercancel', soltarEtiqueta);

  /* ------------------------------------------------- arrastar (mouse/toque) */

  // Controles do cartão que continuam funcionando como sempre (clique, digitação); o resto do cartão arrasta.
  const CONTROLES = 'button, a, input, select, textarea, summary, label, form, .fundida, .fundida-mais';

  painel.addEventListener('pointerdown', (e) => {
    const cartao = e.target.closest && e.target.closest('.cartao');
    if (!cartao || e.button !== 0 || estreita() || e.target.closest(CONTROLES)) return;
    planar.parar(cartao); // pegar um cartão que ainda desliza o segura onde está
    cartao.setPointerCapture(e.pointerId);
    congelar(cartao);
    const [rx, ry] = relativa(cartao);
    arrasto = { alca: cartao, cartao, id: e.pointerId, x0: e.clientX, y0: e.clientY, rx, ry, moveu: false, amostras: [] };
  });

  painel.addEventListener('pointermove', (e) => {
    if (!arrasto || e.pointerId !== arrasto.id) return;
    const dx = e.clientX - arrasto.x0;
    const dy = e.clientY - arrasto.y0;
    if (!arrasto.moveu) {
      if (Math.hypot(dx, dy) < 4) return; // abaixo disso é um clique, não um arrasto
      arrasto.moveu = true;
      arrasto.cartao.classList.add('arrastando');
      arrasto.cartao.style.zIndex = String(++camada);
    }
    const [x, y] = limitar(arrasto.cartao, arrasto.rx + dx, arrasto.ry + dy);
    colocar(arrasto.cartao, x, y);
    crescerMesa(arrasto.cartao);
    agendarSinapses();
    const agora = performance.now();
    arrasto.amostras.push({ t: agora, x: e.clientX, y: e.clientY });
    while (arrasto.amostras.length > 2 && agora - arrasto.amostras[0].t > 120) arrasto.amostras.shift();
    const alvo = cartaoSob(e.clientX, e.clientY, arrasto.cartao);
    if (alvo !== arrasto.alvo) {
      if (arrasto.alvo) arrasto.alvo.classList.remove('alvo-mescla');
      if (alvo) alvo.classList.add('alvo-mescla');
      arrasto.alvo = alvo;
    }
  });

  /* --------------------------------------------- deslize ao soltar (inércia leve) */

  // Ao soltar com velocidade, o cartão continua um pouco e para (atrito exponencial). A posição só é
  // salva quando ele para; pegar o cartão de novo no meio do deslize salva onde ele estiver.
  const planar = (() => {
    const ativos = new Map(); // cartão -> { raf, anterior }
    const TAU = 130;          // ms: quanto maior, mais longe desliza
    const VMAX = 1.1;         // px/ms: limita o deslize a ~140 px mesmo num arremesso forte
    const VMIN = 0.02;        // px/ms: abaixo disso, parou

    function fim(cartao, salvar) {
      const a = ativos.get(cartao);
      if (!a) return;
      cancelAnimationFrame(a.raf);
      ativos.delete(cartao);
      cartao.classList.remove('planando');
      if (salvar && cartao.isConnected) salvarPosicao(cartao, a.anterior);
    }

    function iniciar(a, e) {
      const cartao = a.cartao;
      const anterior = { x: a.rx, y: a.ry };
      const am = a.amostras;
      let vx = 0;
      let vy = 0;
      if (am.length >= 2 && !reduzir.matches) {
        const p = am[0];
        const q = am[am.length - 1];
        const dt = q.t - p.t;
        // só conta se o ponteiro ainda estava andando ao soltar (parou e soltou = sem deslize)
        if (dt > 16 && performance.now() - q.t < 80) { vx = (q.x - p.x) / dt; vy = (q.y - p.y) / dt; }
      }
      const v = Math.hypot(vx, vy);
      if (v < 0.15) { salvarPosicao(cartao, anterior); return; }
      if (v > VMAX) { vx *= VMAX / v; vy *= VMAX / v; }
      let [x, y] = relativa(cartao);
      let ultimo = performance.now();
      cartao.classList.add('planando');
      const passo = (agora) => {
        if (!cartao.isConnected) { ativos.delete(cartao); return; }
        const dt = Math.min(agora - ultimo, 50);
        ultimo = agora;
        const f = Math.exp(-dt / TAU);
        const nx = x + vx * TAU * (1 - f); // integral exata do atrito: independe da taxa de quadros
        const ny = y + vy * TAU * (1 - f);
        const [lx, ly] = limitar(cartao, nx, ny);
        if (lx !== nx) vx = 0; // bateu na borda da mesa: perde a velocidade nesse eixo
        if (ly !== ny) vy = 0;
        x = lx; y = ly;
        vx *= f; vy *= f;
        colocar(cartao, x, y);
        crescerMesa(cartao);
        desenharSinapses();
        if (Math.hypot(vx, vy) < VMIN) { fim(cartao, true); return; }
        ativos.get(cartao).raf = requestAnimationFrame(passo);
      };
      ativos.set(cartao, { raf: requestAnimationFrame(passo), anterior });
    }

    return { iniciar, parar: (cartao) => fim(cartao, true) };
  })();

  function terminarArrasto(e) {
    if (!arrasto || e.pointerId !== arrasto.id) return;
    const a = arrasto;
    arrasto = null;
    a.cartao.classList.remove('arrastando');
    if (a.alvo) a.alvo.classList.remove('alvo-mescla');
    if (a.alca.hasPointerCapture(e.pointerId)) a.alca.releasePointerCapture(e.pointerId);
    if (e.type === 'pointercancel') {
      colocar(a.cartao, a.rx, a.ry);
      agendarSinapses();
      return;
    }
    // Um clique simples não faz nada: os detalhes abrem com dois cliques (ver dblclick abaixo).
    if (a.moveu && a.alvo) mesclarArrasto(a, a.alvo);
    else if (a.moveu) planar.iniciar(a, e);
  }
  painel.addEventListener('pointerup', terminarArrasto);
  painel.addEventListener('pointercancel', terminarArrasto);

  /* ---------------------------------------------------------- teclado */

  const SETAS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

  painel.addEventListener('keydown', (e) => {
    const alca = e.target.closest('.cartao-alca');
    if (!alca) return;
    const cartao = alca.closest('.cartao');
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      abrirFoco(cartao.dataset.key);
      return;
    }
    const seta = SETAS[e.key];
    if (!seta || estreita()) return;
    e.preventDefault();
    const passo = e.shiftKey ? 50 : 10;
    const [rx, ry] = relativa(cartao);
    const [x, y] = limitar(cartao, rx + seta[0] * passo, ry + seta[1] * passo);
    const pendente = salvamentos.get(cartao.dataset.key);
    const anterior = pendente ? pendente.anterior : { x: rx, y: ry };
    if (pendente) clearTimeout(pendente.timer);
    colocar(cartao, x, y);
    crescerMesa(cartao);
    agendarSinapses();
    const timer = setTimeout(() => {
      salvamentos.delete(cartao.dataset.key);
      salvarPosicao(cartao, anterior);
    }, 400);
    salvamentos.set(cartao.dataset.key, { timer, anterior });
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && foco) {
      fecharFoco();
      return;
    }
    if (e.key !== 'n' || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.target.closest('input, textarea, select, [contenteditable]')) return;
    const campo = document.getElementById('nova-titulo');
    if (!campo) return;
    e.preventDefault();
    campo.focus();
    campo.scrollIntoView({ block: 'center' });
  });

  /* ------------------------------------------------------------ cliques */

  painel.addEventListener('click', (e) => {
    const abrir = e.target.closest('[data-abrir]');
    if (abrir) {
      abrirFoco(abrir.dataset.abrir);
      return;
    }
    if (e.target.closest('[data-fechar]')) {
      fecharFoco();
      return;
    }
    // Em telas estreitas não há arrasto: tocar no título abre a gaveta.
    const alca = e.target.closest('.cartao-alca');
    if (alca && estreita()) abrirFoco(alca.closest('.cartao').dataset.key);
  });

  // Dois cliques no cartão abrem os detalhes (exceto sobre botões e campos).
  painel.addEventListener('dblclick', (e) => {
    const cartao = e.target.closest('.cartao');
    if (!cartao || e.target.closest('button, input, select, textarea, a, form')) return;
    window.getSelection()?.removeAllRanges();
    abrirFoco(cartao.dataset.key);
  });

  // Passar o mouse num cartão acende a fibra que o liga ao núcleo.
  function realcar(e, ligado) {
    const cartao = e.target.closest && e.target.closest('.cartao');
    if (!cartao) return;
    painel.querySelectorAll(`.sinapse[data-card="${cartao.dataset.key}"], .sinapse[data-a="${cartao.dataset.key}"], .sinapse[data-b="${cartao.dataset.key}"]`)
      .forEach((s) => s.classList.toggle('destacada', ligado));
  }
  painel.addEventListener('mouseover', (e) => realcar(e, true));
  painel.addEventListener('mouseout', (e) => realcar(e, false));

  /* ------------------------------------------------ formulários (fetch) */

  async function enviar(form) {
    const rolagem = window.scrollY;
    // A largura da mesa muda com as posições: mantém o núcleo parado na tela depois de redesenhar.
    const r0 = document.querySelector('.mesa-rolagem');
    const m0 = document.getElementById('mesa');
    const nucleoNaTela = r0 && m0 ? m0.clientWidth / 2 - r0.scrollLeft : null;
    const focoDentro = gaveta() && gaveta().contains(document.activeElement);
    form.classList.add('enviando');
    let resposta;
    try {
      resposta = await fetch(form.action, {
        method: 'POST',
        body: new FormData(form),
        headers: { 'X-HUD': '1', 'X-HUD-Dia': painel.dataset.dia || '' },
        credentials: 'same-origin',
      });
    } catch (erro) {
      form.classList.remove('enviando');
      mostrarErro('Sem conexão com o servidor. Tente de novo.');
      return false;
    }
    // Sessão expirada vira redirect para o login: recarrega em vez de injetar a página de login.
    if (resposta.redirected || (!resposta.ok && resposta.status !== 422)) {
      window.location.reload();
      return false;
    }
    painel.innerHTML = await resposta.text();
    aplicarFoco();
    ajustarLayout();
    desenharSinapses();
    if (focoDentro && gaveta() && !gaveta().hidden) gaveta().focus();
    const r1 = document.querySelector('.mesa-rolagem');
    const m1 = document.getElementById('mesa');
    if (r1 && m1 && nucleoNaTela !== null) r1.scrollLeft = Math.max(m1.clientWidth / 2 - nucleoNaTela, 0);
    window.scrollTo(0, rolagem);
    return true;
  }

  document.addEventListener('submit', (e) => {
    const form = e.target.closest('form[data-hud]');
    if (!form || form.classList.contains('enviando')) return;
    e.preventDefault();
    // Exclusão sem abrir o cartão: o 1º toque arma ("Excluir?"), o 2º confirma; some sozinho em 3,5 s.
    if (form.dataset.confirmar && !form.classList.contains('armado')) {
      form.classList.add('armado');
      setTimeout(() => form.classList.remove('armado'), 3500);
      return;
    }
    // Concluir: o cartão se dissolve e então vai para Realizadas.
    const status = form.querySelector('input[name="status"]');
    if (status && status.value === 'resolvida' && !reduzir.matches) {
      const cartao = form.closest('.cartao') || (foco && painel.querySelector(`.cartao[data-key="${foco}"]`));
      if (cartao) {
        cartao.classList.add('cartao--saindo');
        form.classList.add('enviando');
        setTimeout(() => { form.classList.remove('enviando'); enviar(form); }, 280);
        return;
      }
    }
    enviar(form);
  });

  // A IA mexe na agenda no servidor; o chat pede aqui o painel novo sem recarregar a página.
  window.hudRecarregarPainel = async (url) => {
    try {
      const r = await fetch(`${url}?data=${encodeURIComponent(painel.dataset.dia || '')}`, { credentials: 'same-origin', headers: { 'X-HUD': '1' } });
      if (!r.ok) return;
      painel.innerHTML = await r.text();
      aplicarFoco(); aplicarRadar(); ajustarLayout(); desenharSinapses();
    } catch (e) { /* sem rede: o painel atualiza na próxima ação */ }
  };

  /* ---------------------------------------------- vida: os cartões flutuam */
  // Cada cartão deriva devagar (duas senoides com fase própria). É só um transform: a posição guardada
  // (left/top) não muda. Pausa ao passar o mouse, ao arrastar e com "reduzir movimento" no sistema.
  const reduzir = window.matchMedia('(prefers-reduced-motion: reduce)');
  const sobre = new Set();
  let t0 = performance.now();
  let ultimo = 0;

  // Antes de arrastar, "assenta" o cartão onde ele está agora (sem salto) e zera a deriva.
  function congelar(cartao) {
    const d = deriva.get(cartao);
    if (!d || (!d.dx && !d.dy)) return;
    const [rx, ry] = relativa(cartao);
    colocar(cartao, rx + d.dx, ry + d.dy);
    d.dx = 0; d.dy = 0; d.peso = 0;
    cartao.style.setProperty('--dx', '0px');
    cartao.style.setProperty('--dy', '0px');
  }

  painel.addEventListener('mouseover', (e) => {
    const c = e.target.closest && e.target.closest('.cartao');
    if (c) sobre.add(c);
  });
  painel.addEventListener('mouseout', (e) => {
    const c = e.target.closest && e.target.closest('.cartao');
    if (c && !c.contains(e.relatedTarget)) sobre.delete(c);
  });

  function viver(agora) {
    requestAnimationFrame(viver);
    if (reduzir.matches || estreita() || document.hidden || !mesa()) return;
    if (agora - ultimo < 33) return; // ~30 quadros por segundo bastam e poupam a CPU
    ultimo = agora;
    const ox = mesa().clientWidth / 2;
    const oy = nucleoY();
    sobre.forEach((c) => { if (!c.isConnected) sobre.delete(c); });
    const dt = Math.min(Math.max(agora - (viver.antes || agora), 0), 100) / 1000; // s desde o último quadro
    viver.antes = agora;
    mesa().querySelectorAll('.cartao').forEach((c) => {
      let d = deriva.get(c);
      if (!d) { d = { dx: 0, dy: 0, peso: 0, t: 0 }; deriva.set(c, d); } // nasce parado e ganha vida aos poucos
      // Cursor em cima: o cartão FICA onde está (sem voltar nem andar); o relógio dele pára e retoma dali.
      if (sobre.has(c) && !(arrasto && arrasto.cartao === c)) return;
      const preso = (arrasto && arrasto.cartao === c) || c.classList.contains('arrastando')
        || c.classList.contains('planando') || c.classList.contains('fundindo');
      if (!preso) d.t += dt;
      d.peso += ((preso ? 0 : 1) - d.peso) * (preso ? 0.25 : 0.035);
      const t = d.t;
      const n = Number.parseInt(c.dataset.key.slice(1), 10) || 1;
      const fx = 0.45 + (n % 7) * 0.05;
      const fy = 0.4 + (n % 5) * 0.06;
      // Órbita: o cartão balança em arco ao redor do núcleo (gira o vetor núcleo→cartão) e "respira" no raio.
      const rx = c.offsetLeft + c.offsetWidth / 2 - ox;
      const ry = c.offsetTop + c.offsetHeight / 2 - oy;
      const ang = d.peso * (0.16 + (n % 4) * 0.03) * Math.sin(t * (0.16 + (n % 5) * 0.035) + n * 1.3) * (n % 2 ? 1 : -1);
      const k = 1 + d.peso * 0.05 * Math.sin(t * 0.33 + n * 0.9);
      const cs = Math.cos(ang);
      const sn = Math.sin(ang);
      let ex = (rx * cs - ry * sn) * k - rx;
      let ey = (rx * sn + ry * cs) * k - ry;
      // Limite suave (tanh): cartões longe do núcleo faziam arcos enormes; assim o passeio fica em ~85px.
      const m = Math.hypot(ex, ey);
      if (m > 0.01) { const f = (85 * Math.tanh(m / 85)) / m; ex *= f; ey *= f; }
      d.dx = ex + d.peso * (10 * Math.sin(t * fx + n * 1.9) + 5 * Math.sin(t * fx * 2.3 + n * 0.7));
      d.dy = ey + d.peso * (12 * Math.sin(t * fy + n * 2.7) + 5 * Math.cos(t * fy * 1.9 + n));
      c.style.setProperty('--dx', `${d.dx.toFixed(2)}px`);
      c.style.setProperty('--dy', `${d.dy.toFixed(2)}px`);
    });
    desenharSinapses();
  }
  requestAnimationFrame(viver);

  window.addEventListener('resize', () => { ajustarLayout(); agendarSinapses(); });
  aplicarFoco();
  aplicarRadar();
  ajustarLayout();
  centralizar();
  {
    const alvo = new URLSearchParams(window.location.search).get('abrir');
    if (alvo && window.hudAbrir(alvo)) history.replaceState(null, '', window.location.pathname + window.location.search.replace(/[?&]abrir=\d+/, ''));
  }
  desenharSinapses();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(agendarSinapses);
})();
