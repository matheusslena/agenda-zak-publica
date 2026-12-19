/* Avisos do Zak: consulta o servidor a cada minuto e mostra notificações do sistema (ou avisos na tela).
   Só roda com a agenda aberta no navegador: as tarefas são cifradas e o servidor não as enxerga trancadas. */
(() => {
  'use strict';
  const slug = document.body.dataset.agenda;
  const suportado = 'Notification' in window;
  const permissao = () => (suportado ? Notification.permission : 'indisponivel');
  const painel = document.getElementById('painel');

  const TEXTOS = {
    granted: 'Notificações ativas neste navegador.',
    default: 'Ainda não autorizadas neste navegador (os avisos saem só dentro da página).',
    denied: 'Bloqueadas pelo navegador. Libere nas permissões do site (ícone de cadeado ao lado do endereço) e recarregue.',
    indisponivel: 'Este navegador não oferece notificações; os avisos saem só dentro da página.',
  };

  function atualizarTela() {
    document.querySelectorAll('[data-avisos-estado]').forEach((el) => { el.textContent = TEXTOS[permissao()]; });
    document.querySelectorAll('[data-avisos-ativar]').forEach((b) => { b.hidden = permissao() !== 'default'; });
  }

  /* ----------------------------------------------------------- mostrar */

  function abrir(aviso) {
    if (!aviso.tarefa) return;
    if (window.hudAbrir && window.hudAbrir(aviso.tarefa)) return;
    window.location.href = `?data=${aviso.data}&abrir=${aviso.tarefa}`;
  }

  function toast(aviso) {
    let caixa = document.getElementById('avisos-toasts');
    if (!caixa) {
      caixa = document.createElement('div');
      caixa.id = 'avisos-toasts';
      caixa.className = 'toasts';
      caixa.setAttribute('role', 'status');
      document.body.append(caixa);
    }
    const el = document.createElement('div');
    el.className = 'toast';
    const t = document.createElement('strong');
    t.textContent = aviso.titulo;
    const p = document.createElement('span');
    p.textContent = aviso.corpo;
    el.append(t, p);
    el.addEventListener('click', () => { abrir(aviso); el.remove(); });
    caixa.append(el);
    setTimeout(() => el.remove(), 14000);
  }

  function mostrar(aviso) {
    if (permissao() === 'granted') {
      try {
        const n = new Notification(aviso.titulo, { body: aviso.corpo, tag: aviso.chave || 'zak', renotify: false });
        n.onclick = () => { window.focus(); n.close(); abrir(aviso); };
        return;
      } catch (e) { /* alguns navegadores só aceitam via service worker: cai para o aviso na tela */ }
    }
    toast(aviso);
  }

  /* ------------------------------------------------------- permissão e teste */

  document.addEventListener('click', async (e) => {
    if (e.target.closest('[data-avisos-ativar]') && suportado) {
      try { await Notification.requestPermission(); } catch (err) { /* ok */ }
      atualizarTela();
      if (permissao() === 'granted') mostrar({ titulo: 'Zak · avisos ativados', corpo: 'Vou te avisar quando uma tarefa precisar de atenção.', chave: 'zak-ativado' });
    }
    if (e.target.closest('[data-avisos-teste]')) {
      mostrar({ titulo: 'Zak · aviso de teste', corpo: 'Se você está vendo isto, os avisos funcionam.', chave: `teste-${Date.now()}` });
    }
  });

  /* ------------------------------------------------------------ consulta */

  let parado = false;
  let emCurso = false;

  async function consultar() {
    if (parado || emCurso || !slug) return;
    const campo = document.querySelector('[name=csrfmiddlewaretoken]');
    if (!campo) return;
    emCurso = true;
    try {
      const r = await fetch(`/agenda/${slug}/avisos/`, {
        method: 'POST', credentials: 'same-origin', headers: { 'X-HUD': '1', 'X-CSRFToken': campo.value },
      });
      if (r.status === 403 || r.redirected) { parado = true; return; } // agenda trancada: para até recarregar
      if (!r.ok) return;
      const { avisos } = await r.json();
      avisos.forEach((a, i) => setTimeout(() => mostrar(a), i * 800));
    } catch (e) { /* sem rede: tenta no próximo minuto */ } finally { emCurso = false; }
  }

  /* ------------------------------------------------- e-mails (se houver conta conectada) */
  // O servidor limita a uma verificação a cada ~4 min por conta; aqui só pedimos de tempos em tempos.
  let verificando = false;
  async function verificarEmails() {
    if (parado || verificando || !slug || document.body.dataset.emails !== '1') return;
    const campo = document.querySelector('[name=csrfmiddlewaretoken]');
    if (!campo) return;
    verificando = true;
    try {
      const r = await fetch(`/agenda/${slug}/emails/sincronizar/`, {
        method: 'POST', credentials: 'same-origin', headers: { 'X-HUD': '1', 'X-CSRFToken': campo.value },
      });
      if (r.status === 403 || r.redirected) { parado = true; return; }
      if (!r.ok) return;
      const d = await r.json();
      if (d.criadas && d.criadas.length) {
        mostrar({ titulo: `Zak criou ${d.criadas.length} tarefa${d.criadas.length > 1 ? 's' : ''} a partir de e-mails`,
                  corpo: d.criadas.slice(0, 3).join(' · '), chave: `email-${Date.now()}` });
        const url = document.getElementById('ia')?.dataset.painelUrl;
        if (url && window.hudRecarregarPainel) window.hudRecarregarPainel(url);
      }
      if (d.sugestoes) {
        mostrar({ titulo: `${d.sugestoes} pedido${d.sugestoes > 1 ? 's' : ''} por e-mail esperando o seu OK`,
                  corpo: 'Abra “E-mails” no topo do painel para aprovar ou descartar.', chave: `sug-${Date.now()}` });
      }
    } catch (e) { /* sem rede: tenta depois */ } finally { verificando = false; }
  }

  atualizarTela();
  if (painel) {
    setTimeout(consultar, 4000);
    setInterval(consultar, 60000);
    setTimeout(verificarEmails, 12000);
    setInterval(verificarEmails, 5 * 60000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) consultar(); });
  }
})();
