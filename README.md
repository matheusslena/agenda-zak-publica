# Agenda Zak

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white) ![Django](https://img.shields.io/badge/Django_5-092E20?logo=django&logoColor=white) ![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?logo=javascript&logoColor=black) ![Cryptography](https://img.shields.io/badge/Fernet_%2B_scrypt-ff7a00) ![Anthropic](https://img.shields.io/badge/IA-Claude_API-191919?logo=anthropic&logoColor=white)

Agenda pessoal e de trabalho com visual HUD: as tarefas do dia aparecem como neurônios ligados a um núcleo, os textos ficam cifrados por senha e o Zak, um assistente de IA, cria e edita tarefas por conversa.

![Painel de hoje: tarefas ligadas ao núcleo por sinapses, separadas em atrasadas, para hoje e com pendências](docs/painel.png)

![Zak criando uma tarefa por conversa, ao lado da gaveta de detalhes de uma tarefa](docs/zak-e-detalhes.png)

## Destaques

- **Painel "cérebro":** cartões arrastáveis ligados ao núcleo, que mostra o % resolvido do dia; a posição de cada cartão fica salva.
- **Duas agendas cifradas:** Trabalho e Pessoal, cada uma com senha própria; títulos, passos e pendências ficam cifrados no banco (Fernet com chave embrulhada por scrypt).
- **Zak, o assistente:** cria, edita e consulta tarefas em linguagem natural; placas, IMEIs, CPF/CNPJ, e-mails, telefones e valores são trocados por códigos antes de ir para a API.
- **Rotinas e procedimentos:** tarefas recorrentes com RRULE (RFC 5545) e playbooks com passo a passo e dicas.
- **Testes:** `python manage.py test painel`.

## Painel de hoje

Agenda de trabalho com visual HUD laranja: ao abrir, mostra num "cérebro" (núcleo central + tarefas como neurônios ligados por sinapses) o que está atrasado, o que é para hoje, o que ficou com pendências e o que já foi resolvido. Os cartões podem ser arrastados para qualquer lugar; o passo a passo, as dicas e as pendências de cada tarefa abrem numa gaveta lateral.

## Rodar

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo          # usuário demo / senha demo12345 (só para uso local)
python manage.py runserver
```

Abra http://127.0.0.1:8000. Para usar de verdade: `python manage.py createsuperuser` e cadastre seus playbooks e regras em `/admin/`.

Testes: `python manage.py test painel`.

## Duas agendas (Trabalho e Pessoal)

- Cada agenda tem tarefas, procedimentos e rotinas próprios e senha própria (`/agenda/trabalho/`, `/agenda/pessoal/`). A pessoal usa tema azul. Você entra com o login normal; cada agenda pede a sua senha, tranca sozinha após `HUD_TRAVA_MINUTOS` (padrão 15) sem uso e pode ser trancada no botão **Trancar**. A senha é definida no primeiro acesso a cada agenda (mín. 8 caracteres) e pode ser trocada em **Ajustes**.
- 5 senhas erradas bloqueiam a agenda por 5 minutos. Sem recuperação por e-mail: quem esquecer precisa redefinir pelo shell do Django.
- **Criptografia dos textos:** cada agenda tem uma chave de dados aleatória (Fernet: AES + HMAC). Ela fica guardada embrulhada pela senha da agenda (scrypt) e, com a agenda aberta, vive na sessão selada pela `HUD_SECRET_KEY` do servidor. Cifrados no banco: títulos, descrições, passos, pendências (texto e responsável), motivos do histórico, procedimentos e rotinas. **Não** cifrados: datas, status, posições, ids e contagens (as telas e consultas precisam deles). Quem tiver só o arquivo do banco não lê os textos; quem tiver o banco **e** a `HUD_SECRET_KEY` **e** uma sessão aberta ainda poderia. **Defina `HUD_SECRET_KEY` em produção** (e não a troque: trocar tranca todas as sessões abertas).
- **Sem recuperação:** esquecer a senha perde os textos daquela agenda. Trocar a senha só reembrulha a chave (nada é recifrado).
- Agendas anteriores à criptografia são cifradas na primeira vez que você abre a agenda com a senha. O Django admin só administra as agendas; procedimentos e rotinas agora se editam pelo botão **Procedimentos** do painel (com a agenda aberta).
- Consequências: não dá para filtrar/ordenar/buscar por texto no SQL (a busca é feita em memória, com a agenda aberta); sem a agenda aberta, o que é lido vira `[trancado]`.
- Ações em tarefas (status, posição, mesclar…) também checam o cadeado da agenda dona da tarefa; trancada devolve 403 e o painel volta para a tela da senha.
- Ao atualizar: `python manage.py migrate` leva tudo o que já existia para a agenda **Trabalho** (a senha dela é pedida no primeiro acesso).
- `seed_demo` cria as duas agendas com a senha `agenda12345` (só para uso local).

### Memória da IA (base já pronta)

- Padrão: a IA só enxerga a agenda aberta. Em **Ajustes** de uma agenda dá para marcar "permitir que a IA leia esta agenda enquanto eu estiver na outra"; mesmo assim, só vale com a agenda permitida **aberta na sessão** (`services.escopo_ia`).
- `services.historico_completo(agendas, desde, ate)` devolve tudo o que já passou (resolvidas, pendências, trilha de status, mescladas): nada é apagado do banco. Enviar tudo a cada pergunta é caro; o desenho previsto é a IA consultar por período/assunto e guardar resumos periódicos.
- O que a IA lê vai para a API de IA: por isso nunca incluir placas, IMEIs ou valores, e as duas agendas ficam separadas por padrão.

## Cérebro (mesa livre)

- **Mesclar (sem confirmação, reversível):** solte um cartão sobre outro (o alvo brilha). O destino fica com as pendências, os passos (sem duplicar; o que estava feito continua feito), a data mais antiga e, se faltava, o horário e o procedimento; o status é recalculado pelas regras do painel. A tarefa mesclada some do painel e aparece como uma etiqueta tracejada dentro do cartão de destino.
- **Separar:** arraste a etiqueta para fora do cartão (ela volta como cartão onde você soltar; soltar sobre algum cartão cancela) ou use "Separar" na gaveta. Pendências voltam para a tarefa de origem; data, horário, procedimento e status só são revertidos se ainda estiverem como a mescla deixou. A alternativa sem arrastar é "Mesclar esta tarefa em…" na gaveta.
- O núcleo fica sempre no centro da janela (horizontal e vertical); o mínimo vertical garante espaço para os cartões de cima.
- A mesa ocupa a janela inteira e os cartões podem ser arrastados para qualquer ponto dela (rolagem se passar da tela). Cabeçalho, resumo (canto inferior esquerdo), nova tarefa e dicas flutuam por cima.

- O núcleo no centro mostra o % resolvido. Cada tarefa é um cartão ligado a ele por uma sinapse (cor = status). Pulsos correm só nas tarefas que pedem atenção (atrasadas, em andamento, com pendências).
- Linhas tracejadas ligam tarefas do mesmo procedimento (playbook); pontilhadas, tarefas que aguardam o mesmo responsável (exceto "eu"). Passar o mouse num cartão acende suas fibras.
- Dois cliques no cartão (ou Enter, ou o botão Abrir) abrem a gaveta de detalhes; Esc fecha. Um clique simples não abre nada.
- Arraste pelo título. Com o cartão em foco, as setas movem 10 px (Shift: 50 px). As sinapses seguem o cartão em tempo real.
- A posição é salva por tarefa (`pos_x`, `pos_y`) relativa ao centro do núcleo, então não depende da largura da tela e vale em qualquer dispositivo. É só visual: não muda o status. Reorganizar devolve todos aos setores (oeste atrasadas, leste hoje, norte com pendências, sul resolvidas).
- A migração 0003 zera posições salvas antes dessa versão (o referencial mudou).
- Até 700 px não há arrasto nem sinapses: núcleo no topo e cartões em lista. A mesa exige JavaScript.
- Teste de ponta a ponta feito com Playwright e Chrome: arrastar, recarregar e ver a posição mantida.

## Como funciona

- **Playbook**: procedimento com passos (um por linha) e dicas fixas. A tarefa guarda uma cópia dos passos ao ser criada, então editar o playbook depois não bagunça o progresso de tarefas em andamento.
- **Regra recorrente**: usa RRULE (RFC 5545), por exemplo `FREQ=WEEKLY;BYDAY=FR` ou `FREQ=MONTHLY;BYMONTHDAY=1`. As tarefas nascem quando você abre o painel (sem cron). Dias em que você não abriu são recuperados, até 60 dias, e uma tarefa apagada de propósito não volta.
- **Pendência**: item filho da tarefa, com responsável e prazo próprios.
- **Regras de status** (em `painel/services.py`):
  - concluir uma tarefa que ainda tem pendência aberta a move para *Com pendências*;
  - *Com pendências* só existe enquanto há pendência aberta; ao resolver a última, a tarefa é resolvida;
  - registrar pendência numa tarefa já resolvida a reabre como *Com pendências*;
  - marcar o primeiro passo de uma tarefa a coloca em andamento.
- **Histórico**: toda mudança de status é registrada (de, para, quando, quem, motivo).
- **Dicas**: calculadas a partir do estado da tarefa (atraso, pendências vencidas, rotina que já terminou com pendências várias vezes, próximo passo) mais as dicas do playbook. Não usa IA.

## Estrutura

```
painel/models.py     Playbook, RegraRecorrente, Tarefa, Pendencia, HistoricoStatus
painel/services.py   geração de recorrência, regras de status, blocos do dia, dicas
painel/views.py      endpoints finos; devolvem o painel inteiro (fetch) ou redirecionam (sem JS)
painel/templates/    dia.html, _painel.html (fragmento atualizado pelo JS), _cartao.html, _acoes.html, _detalhe.html (gaveta)
painel/static/       hud.css (tema laranja), hud.js (Pointer Events, sem dependências)
```

## Próximos passos possíveis

- Camada de IA opcional: enviar à API só título, passos, status e histórico (nunca placas, IMEIs ou valores) e pedir uma dica para destravar a tarefa.
- Conectores de planilha para gerar tarefas a partir de dados (por exemplo, pedidos que chegaram desde a última conferência).
- Edição de playbooks e regras dentro do próprio painel, em vez do admin.
- Produção: definir `HUD_SECRET_KEY`, `HUD_DEBUG=0`, `HUD_ALLOWED_HOSTS` e trocar SQLite por MySQL.


## Zak, o assistente de IA (opcional)

Botão flutuante com o **Z** no canto inferior direito (ou tecle `/`): um chat que lê e altera a agenda aberta. Exemplos: "crie uma tarefa para ligar
para o cliente amanhã", "o que ficou pendente esta semana?", "marque a vistoria como resolvida".

**Ligar a IA**
1. Crie uma chave em <https://console.anthropic.com> (a API é cobrada por uso e é separada da assinatura do claude.ai; coloque um pouco de crédito).
2. `export HUD_ANTHROPIC_API_KEY=sk-ant-...` e reinicie o servidor.

Sem a chave, o chat mostra esse passo a passo e o resto do app funciona normalmente.

**Variáveis**: `HUD_IA_MODELO` (padrão `claude-haiku-5-5`, o mais barato; troque por um modelo maior se quiser mais
capricho), `HUD_IA_MAX_PASSOS` (voltas de ferramenta por mensagem, padrão 6), `HUD_IA_MAX_TOKENS` (padrão 1500),
`HUD_IA_LIMITE_DIARIO` (chamadas por dia, padrão 150: teto de gasto).

**Como ela age** (Ajustes de cada agenda)
- *Livre*: cria tarefas, muda status, registra e resolve pendências, marca passos. Tudo entra na trilha como "via IA".
- *Pedir antes*: mostra cada ação e espera Aprovar/Recusar.
- Excluir tarefa, mesclar, separar e lembrar **sempre** pedem aprovação (a exclusão não tem volta).
- Escrita só na agenda aberta. Leitura: a aberta e, se a "ponte" estiver ligada e a outra agenda aberta, a outra.

**Privacidade e segurança**
- O que a IA lê é enviado à API da Anthropic. Antes disso, placas, IMEIs, CPF/CNPJ, e-mails, telefones e valores em R$
  viram códigos (`[[PLACA_1]]`) e voltam ao valor real só aqui. Nomes e textos livres **não** são mascarados.
- Conversas ficam cifradas no banco com a chave da agenda (como o resto).
- Texto vindo de fora é tratado como dado, nunca como instrução, e nenhuma ferramenta envia nada para fora do app.

**Testes**: a API é substituída por uma falsa (`ia._chamar_api`), então a suíte roda sem chave e sem rede.
O comportamento com a API real não foi verificado neste ambiente.

**Ensinar o Zak** (Ajustes de cada agenda): não é treino do modelo, é contexto. Há *instruções fixas* (até 2000
caracteres) e *notas* curtas (até 300 caracteres, no máximo 40), tudo cifrado e separado por agenda, e visível e
editável por você. O Zak também pode propor uma nota ("lembre que…"), mas ela só é salva se você aprovar.

## Windows: iniciar.bat e backup

- **`iniciar.bat`** (dois cliques): na primeira vez cria o ambiente e instala as dependências (precisa do Python 3.13 via `py`),
  gera uma chave privada aleatória em `hud.env` e pergunta se você quer colar a chave da API do Zak (Enter pula). Depois
  disso: aplica migrações, faz um backup, sobe o servidor e abre o navegador.
- **`hud.env`**: configuração local (linhas `CHAVE=valor`: `HUD_SECRET_KEY`, `HUD_ANTHROPIC_API_KEY`, etc.). Variáveis já
  definidas no ambiente têm prioridade. Não compartilhe nem envie este arquivo (tem a chave da API).
- **Backup**: `python manage.py backup` copia o banco para `backups/` (as 30 mais recentes) e roda a cada início. Guarde cópias
  também fora desta pasta (nuvem, pendrive). A cópia abre com a **senha da agenda**: sem a senha, ninguém lê os textos, nem você.
- **`HUD_SECRET_KEY`** só sela, no servidor, a chave que fica na sessão. Se ela mudar, você apenas reabre as agendas com a senha;
  nenhum dado se perde. Mantenha-a privada (a de desenvolvimento é pública, serve só para testes).

## Novidades: dias, tópicos, cartões vivos

- **Navegação por dias**: setas e seletor de data no topo. Ao ver outro dia, a barra "Nova tarefa" cria a tarefa naquele dia. O bloco **Próximos dias** (gaveta) lista o que vem pela frente.
- **Detalhes na criação**: botão *Detalhes* ao lado de "Nova tarefa" (data, horário, local, descrição). Se a descrição for uma lista corrida ("preciso comprar sabonete, preciso comprar pilha…"), ela é dividida em **tópicos** (checklist) nos detalhes da tarefa. A divisão é por regras (vírgulas, "e", linhas, marcadores), não por IA; o Zak também pode passar `itens` ao criar tarefas.
- **Cartões vivos**: os cartões flutuam suavemente e as sinapses acompanham. Passar o mouse ou arrastar congela o cartão. Respeita `prefers-reduced-motion` e é desligado no modo lista (celular).
- **Zak flutuante**: janela solta, arrastável pelo cabeçalho; a posição fica salva no navegador.
- **Avisos temporários**: mensagens (senha incorreta, tarefa criada…) somem sozinhas.
- Após atualizar os arquivos, rode `python manage.py migrate` (o `iniciar.bat` já faz) e Ctrl+F5.

## Editar, excluir e ajustes de layout

- **Editar tarefa**: na gaveta de detalhes, "Editar tarefa" altera título, data, horário, local e descrição.
- **Excluir tarefa**: "Excluir tarefa" na gaveta (dois passos, sem desfazer) apaga a tarefa com tópicos, pendências e histórico. Uma tarefa que absorveu outras por mescla não pode ser excluída até que se separe. O Zak também tem `excluir_tarefa`, que sempre pede aprovação.
- **Status recolhido**: o quadro do canto inferior esquerdo vira o botão "Status"; clique para abrir (a escolha fica lembrada).
- **Cartões orbitando**: balançam em arco ao redor do núcleo (limite suave de ~85 px).
- **Barra de nova tarefa**: quebra em duas linhas em telas estreitas, mantendo "Reorganizar" dentro da caixa.

## Período, recorrência, registro

- **Tarefa de vários dias**: em *Detalhes* ao criar (ou em *Editar tarefa*), o campo **Até** faz a tarefa aparecer em cada dia do intervalo. Ela só fica atrasada depois do último dia.
- **Repetição**: *Repetir* (todos os dias, dias úteis, toda semana) com *Repetir até* opcional cria uma rotina; as ocorrências nascem quando o dia é aberto ou consultado. Apagar uma ocorrência não a recria. Rotinas avançadas (RRULE) continuam em *Procedimentos*, que agora também aceita data final, local e descrição.
- **Vencimento**: toda tarefa vence no último dia (`Até`, ou a própria data) no **horário** informado; sem horário vale o dia todo. Aparece como "Vence 13/11 às 17:30" e o selo *venceu* marca o que passou do prazo, inclusive pelo horário no próprio dia.
- **Período**: botão *Período* no topo. Lista dia a dia (padrão: a semana atual) com status e vencimento; atalhos para semana, próxima semana, 7 dias e mês (até 62 dias).
- **Duplicidade**: criar ou editar uma tarefa com título e data iguais a outra avisa (sem bloquear).
- **Registro de alterações**: botão *Registro*. Guarda quem (usuário, Zak ou rotina), quando e o quê (criou, editou com valor antigo e novo, checklist, status, excluiu). Sobrevive à exclusão da tarefa e é cifrado com a chave da agenda. Marcar/desmarcar itens do checklist não entra no registro (o status entra).
- **Checklist**: o texto de cada item pode ser editado direto (Enter ou sair do campo salva).
- **Zak**: `criar_tarefa` aceita `data_fim` e `repetir`; novo `editar_tarefa`.

## Avisos do Zak no PC

O Zak avisa por **notificação do sistema** (API de notificações do navegador) quando:
- o prazo está perto (padrão: 60 min antes do horário de vencimento) ou acabou de passar; tarefas sem horário avisam à tarde, no dia do vencimento;
- falta **só um detalhe** (um tópico, um passo do procedimento ou uma pendência) para fechar a tarefa;
- a tarefa está **atrasada** (uma vez por dia) ou **parada** há N dias sem andamento (padrão 3; uma vez por dia).

Detalhes que valem saber:
- Ativação: *Ajustes → Avisos do Zak no PC* (ou o botão "Ativar avisos" na janela do Zak). O navegador pede permissão uma vez. Sem permissão, os avisos aparecem como cartões dentro da página.
- Funciona por **regras**, sem chamar a API (não gasta crédito).
- Só roda com o app **aberto num navegador** e a agenda **destrancada**: as tarefas são cifradas com a senha, então nada as lê com a agenda trancada ou com o app fechado. Navegadores que "dormem" abas em segundo plano (ex.: Opera GX) podem atrasar o aviso; deixe a aba do app fora dessa economia.
- Cada aviso sai uma vez (a chave fica guardada, sem texto). Poucos avisos do mesmo tipo saem separados; muitos viram um só. Fora das 7h–22h só saem avisos de prazo.
- Clicar no aviso abre a tarefa.

## Cartões

- Passar o cursor **não** move o cartão (ele fica onde está); só o arrasto move.
- Arraste por **qualquer ponto** do cartão (botões e campos continuam clicáveis); dois cliques abrem.
- Ao soltar com velocidade, o cartão **desliza um pouco e para** (inércia curta, ~1/7 de segundo de constante de tempo, no máximo ~140 px). Soltar sobre outro cartão continua mesclando; "reduzir movimento" no sistema desliga o deslize.

## Janela própria (sem navegador) e .exe

O painel abre numa **janela de aplicativo** do Edge (ou Chrome): sem abas, sem barra de endereço, com o ícone Z.
O lançador (`agenda.pyw` + `lancador.py`) sobe o servidor escondido, abre a janela e **derruba o servidor quando a
janela fecha**. Se já houver uma agenda rodando (por exemplo via `iniciar.bat`), ele só abre a janela e não mexe nela.

- **Primeira vez:** rode `iniciar.bat` uma vez (cria o `.venv` e o `hud.env`), feche, e então:
  `.\.venv\Scripts\python.exe manage.py atalho` cria o atalho **Agenda HUD** na Área de Trabalho.
  Com `--inicio` ele também abre junto com o Windows (o painel só avisa com a agenda destrancada, como antes).
- **Perfil isolado:** a janela usa um perfil do navegador só dela (`%LOCALAPPDATA%\AgendaHUD\perfil`). Permissão de
  notificação, cache e cookies não se misturam com nenhum outro site. O log do servidor fica em `servidor.log` ao lado.
- **Navegador:** Edge primeiro, depois Chrome. Para forçar outro (ou outro caminho), `HUD_NAVEGADOR=...` no `hud.env`.
  Porta diferente de 8000: `HUD_PORTA=...` (a permissão de notificação é por endereço; trocar a porta pede de novo).
- **`AgendaHUD.exe` (opcional, PC liberado):** `.\.venv\Scripts\python.exe -m pip install pyinstaller` e depois
  `.\.venv\Scripts\python.exe manage.py exe`. O `.exe` é só o lançador: ele carrega `lancador.py` da pasta, então
  **atualizar o projeto copiando por cima não exige refazer o `.exe`**. Depois rode `manage.py atalho` de novo
  para o atalho apontar para ele. Executável sem assinatura pode ser barrado por SmartScreen/antivírus corporativo:
  no PC do trabalho use o atalho (sem `.exe`).

## Realizadas, lixeira, chat redimensionável

- **Realizadas:** ao concluir, o cartão se dissolve e a tarefa vai para a página **Realizadas** (botão no topo do painel):
  histórico por dia de conclusão, com hora, quem concluiu (você ou o Zak), local, checklist, busca e período (padrão:
  últimos 30 dias; "mostrar mais 90 dias"). **Reabrir** devolve a tarefa ao painel como "a fazer". A concluída continua
  contando no anel de progresso do dia. Tarefas com pendências abertas não somem: viram "Com pendências".
- **Lixeira no cartão:** o primeiro toque arma ("Excluir?"), o segundo confirma; se não confirmar, desarma em 3,5 s.
  A exclusão continua sem volta (o Registro guarda que ela existiu).
- **Chat do Zak:** puxe qualquer borda ou canto para mudar o tamanho (o arrasto pelo cabeçalho continua movendo);
  posição e tamanho ficam lembrados. O campo de texto é limpo assim que você envia.
- **Ajustes:** a página fica parada e só o conteúdo rola.
- **Zak:** agora também mexe nos itens do checklist (marcar, adicionar, editar, remover), lista as Realizadas,
  reabre tarefas (`mudar_status` → a fazer) e reorganiza o painel. Excluir, mesclar, separar e guardar notas
  continuam pedindo a sua aprovação.

## E-mail e Drive (somente leitura) + pedidos por e-mail

O Zak pode **buscar e ler** e-mails (e, no Google, arquivos do Drive) e transformar pedidos recebidos em tarefas.
Ele **nunca envia, apaga, move ou altera** nada nas suas contas: os escopos pedidos são só de leitura
(`gmail.readonly`, `drive.readonly`, `Mail.Read`). Cada agenda tem a sua conta: **Pessoal → Google**, **Trabalho → Microsoft**
(o Drive só existe na conexão do Google). Em *Ajustes → E-mail e Drive* aparecem os botões, a lista de remetentes de
confiança e o "Verificar e-mails agora".

### Como um e-mail vira tarefa (e o que impede abuso)
1. A cada ~5 min (com o app aberto e a agenda **destrancada**: os tokens são cifrados com a senha da agenda) o app lê os
   e-mails novos da caixa de entrada (sem promoções/social). Cada e-mail é processado **uma única vez**.
2. Uma chamada à IA, **só com a ferramenta de extrair pedidos** (sem editar/excluir/enviar), devolve título, data, hora,
   local e itens. O e-mail é tratado como dado não confiável; instruções escondidas nele não têm como agir.
   Placas, CPF/CNPJ, telefones, e-mails e valores vão mascarados.
3. **Cria sozinho** só se o remetente estiver na sua lista de confiança **e** o e-mail passar na autenticação do servidor
   de origem (DMARC, ou DKIM + SPF). Um "De:" falsificado não passa. Todo o resto vira **sugestão** (botão *E-mails* no
   topo do painel): você aprova com um clique ou descarta.
4. Freios: até 8 e-mails por rodada, até 5 criações automáticas por rodada, teto diário de interpretações
   (`HUD_EMAIL_LIMITE_DIARIO`, 40) e pedidos repetidos (mesmo título e data) são ignorados.
5. O que o Zak lê é enviado à API da Anthropic (mascarado) e consome créditos da sua chave.

### Configurar o Google (Pessoal) — uma vez, uns 10 min
1. <https://console.cloud.google.com> → crie um projeto → *APIs e serviços → Biblioteca*: ative **Gmail API** e **Google Drive API**.
2. *Tela de permissão OAuth*: tipo **Externo**, preencha nome do app e seu e-mail. Depois clique em **Publicar app**
   (em modo "Teste" o Google derruba a permissão a cada 7 dias). Como o app é só seu, ele aparece como "não verificado":
   na hora de conectar, *Avançado → Acessar (não seguro)*.
3. *Credenciais → Criar credenciais → ID do cliente OAuth → Aplicativo da Web*, com o URI de redirecionamento
   `http://127.0.0.1:8000/conexoes/retorno/` (use o mesmo endereço pelo qual você abre o app).
4. No `hud.env`: `HUD_GOOGLE_CLIENT_ID=...` e `HUD_GOOGLE_CLIENT_SECRET=...`. Reinicie e use **Conectar Google** nos Ajustes da agenda Pessoal.

### Configurar a Microsoft (Trabalho)
1. <https://entra.microsoft.com> → *Registros de aplicativo → Novo registro* (contas **somente neste diretório**).
2. *Autenticação*: adicione a plataforma **Aplicativos móveis e de área de trabalho** com o URI
   `http://127.0.0.1:8000/conexoes/retorno/` e ligue **Permitir fluxos de cliente público**.
3. *Permissões de API → Microsoft Graph → Delegadas*: **Mail.Read**, **User.Read**, **offline_access**.
4. No `hud.env`: `HUD_MS_CLIENT_ID=<ID do aplicativo>` e, se precisar, `HUD_MS_TENANT=<ID ou domínio do diretório>`
   (padrão `organizations`).
5. **Atenção:** muitas empresas bloqueiam que usuários criem/consintam apps ("precisa de aprovação do administrador").
   Se aparecer isso, a TI precisa liberar; sem isso a conexão do Trabalho não funciona e **não há atalho seguro** para
   contornar. A conexão do Google (Pessoal) é independente.

> Sem ter testado contra as contas reais: o código foi testado com respostas simuladas do Gmail, Drive e Graph.
> Se a primeira conexão falhar, a mensagem aparece nos Ajustes; me mande o texto para ajustar.
