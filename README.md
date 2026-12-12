# Radar DOU & Gestor de Concursos

Plataforma enxuta, responsiva (PWA instalável no celular) e **100% gratuita** para acompanhamento do **Diário Oficial da União (`pesquisa.in.gov.br`)**, **concursos públicos já abertos e em andamento** (com destaque para o **Acre** e âmbito nacional), auditoria de cronograma completo com **Gemini 2.5 Flash**, agendamento direto no **Google Agenda** e alertas no **Telegram**.

---

## 1. Como Configurar suas Chaves Gratuitas (Render & GitHub)

### A) `GEMINI_API_KEY` (Google AI Studio)
1. Acesse [aistudio.google.com/apikey](https://aistudio.google.com/apikey) e clique em **Create API key**.
2. Cole o código gerado em `GEMINI_API_KEY`.

### B) `SUPABASE_URL` e `SUPABASE_KEY` (Banco de Dados PostgreSQL)
1. Em [supabase.com/dashboard](https://supabase.com/dashboard), abra seu projeto e vá em **SQL Editor → New query**.
2. Cole o conteúdo de [`schema.sql`](schema.sql) e clique em **Run** (necessário apenas na primeira vez).
3. Em **Settings → API Keys / Data API**, copie a **Project URL** (`SUPABASE_URL`) e a **Secret key (`sb_secret_...`)** (`SUPABASE_KEY`).

### C) `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` (Alertas no Telegram)
1. No aplicativo do Telegram, abra o perfil oficial **[@BotFather](https://t.me/BotFather)** e envie o comando `/newbot`.
2. Escolha um nome e um `@usuario_bot`; o BotFather responderá com o **`TELEGRAM_BOT_TOKEN`** (ex.: `123456789:AAF...`).
3. Abra o seu novo bot no Telegram e toque em **Começar (`/start`)**.
4. No painel web do Radar DOU, clique no botão **Telegram** no topo e depois em **"Descobrir Chat ID & Enviar Teste"** — o sistema descobrirá automaticamente o seu número de `TELEGRAM_CHAT_ID` e enviará uma mensagem de confirmação.

### D) `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET` (Sincronização Automática Google Agenda via Cloud Console)
1. Acesse [console.cloud.google.com](https://console.cloud.google.com), crie um projeto gratuito (ex.: `Radar DOU`) e ative a **Google Calendar API** em **APIs e Serviços → Biblioteca**.
2. Em **Tela de permissão OAuth (OAuth consent screen)**, escolha **Externo**, preencha nome e e-mail, publique o app (ou adicione seu Gmail em **Usuários de teste**).
3. Em **Credenciais → Criar credenciais → ID do cliente OAuth**, escolha **Aplicativo da Web** e adicione em **URIs de redirecionamento autorizados**:
   `https://SEU-APP.onrender.com/auth/google/callback` (o botão **Google Auto** no topo do site mostra o link exato pronto para copiar).
4. Salve `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET` nas variáveis de ambiente do **Render** (e nos Secrets do **GitHub Actions**).
5. No site, clique em **Google Auto → Autorizar e Conectar Google Agenda**. A partir daí, clicar em **Programar Concurso** (ou qualquer retificação futura no DOU) grava e atualiza todas as etapas automaticamente na agenda **"Radar DOU — Meus Concursos"**.

---

## 2. Como Funciona o "Programar Concurso", Sentinela DOU e Acervo de Links

1. **Programar Concurso + Sincronia Automática:** A IA estrutura todas as datas do edital, verifica colisões de prova e, com o Google Cloud conectado, grava/atualiza os eventos direto na sua Google Agenda via API (mantendo também download `.ics` e agendamento 1-clique como contingência).
2. **Sentinela de Lançamento do DOU:** Em segundo plano no servidor (a cada **5 min** na janela de publicação das 03h30–08h30 BRT em dias úteis e **15 min** no restante do expediente) + workflow sentinela no GitHub Actions, o sistema consulta `pesquisa.in.gov.br` e publica automaticamente a edição assim que o DOU do dia (ou edição extra) sai.
3. **Acervo Permanente de Links:** Todos os links de cadernos do DOU, páginas oficiais, editais e retificações registrados pelo sistema ficam arquivados de forma cumulativa (append-only) na sub-aba **Acervo Permanente de Links** para consulta futura.

---

## 3. Execução Local

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Sincronizar DOU + Concursos Abertos + Previstos (ou --smart-sentinel):
python -m worker.pipeline

# Iniciar servidor web (com sentinela em background):
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

---

## 4. Deploy Gratuito no Render e Sentinela no GitHub Actions

1. **Render (Site + PWA Instalável no Celular):** Conecte o repositório `villeneive/Projeto-DOU` em [dashboard.render.com/blueprints](https://dashboard.render.com/blueprints). O arquivo [`render.yaml`](render.yaml) configura tudo automaticamente. No celular, toque em **Baixar App** (Android) ou **Compartilhar → Adicionar à Tela de Início** (iPhone).
2. **GitHub Actions (Sentinela Automática):** Em **Settings → Secrets and variables → Actions** no GitHub, cadastre `GEMINI_API_KEY`, `SUPABASE_URL`, `SUPABASE_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` e `APP_BASE_URL` (URL pública do seu app no Render).
