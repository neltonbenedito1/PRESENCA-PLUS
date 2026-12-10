# Deploy do PRESENÇA+ através do Cloudflare

## O que o Cloudflare publica

O ficheiro `wrangler.toml` configura Wrangler para publicar o Worker `cloudflare/worker.js` e servir a pasta `static/`. Isto resolve a falha do log em que Wrangler não conseguia detectar a pasta de ficheiros estáticos.

O Worker funciona como gateway:
- serve os recursos estáticos de `/static/`;
- encaminha os restantes pedidos HTTP para o backend Flask;
- preserva cookies e cabeçalhos necessários à sessão;
- não coloca páginas ou respostas com dados pessoais em cache;
- disponibiliza `GET /__edge-health` para confirmar que a camada Cloudflare está activa.

**O Worker não executa o Flask e não guarda a base de dados SQLite.** O backend Flask precisa de continuar num computador ou servidor com armazenamento persistente. Não configure o URL do Worker como backend, pois isso criaria um ciclo de encaminhamento.

## 1. Preparar o backend Flask

Depois de clonar/copiar o repositório para o servidor e instalar as dependências, execute o configurador incluído:

- Linux/macOS: `bash scripts/configure_flask_production.sh`
- Windows: `py -3 scripts/configure_flask_production.py` (ou execute `scripts\\configure_flask_production.bat`)

O configurador Python é multiplataforma. O script cria `.env` a partir de `.env.example` quando necessário e configura:

- `APP_ENV=production`;
- `COOKIE_SECURE=1`;
- `TRUST_PROXY_HEADERS=1`;
- uma `SECRET_KEY` aleatória e forte, gerada no próprio servidor se a chave actual estiver ausente, for de exemplo ou for demasiado curta.

Uma chave válida já existente é preservada. O ficheiro `.env` recebe permissões restritas (`0600`) e nunca deve ser enviado para GitHub. O configurador não imprime nem revela a chave. Execute-o novamente apenas quando pretender aplicar estas definições ao backend.

**Importante:** `TRUST_PROXY_HEADERS=1` só é seguro quando o backend não está exposto directamente à Internet e só recebe tráfego através do Worker/túnel/proxy de confiança. Restrinja a porta do Gunicorn a localhost/rede privada e não permita que clientes arbitrários enviem cabeçalhos `X-Forwarded-*`.


No servidor que vai guardar os dados, instale o projecto e configure o ambiente:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Crie o ficheiro `.env` a partir de `.env.example` e defina, no mínimo:

```dotenv
APP_ENV=production
SECRET_KEY=COLOQUE_AQUI_UMA_CHAVE_LONGA_E_ALEATORIA
APP_TIMEZONE=Africa/Maputo
DATABASE_PATH=/srv/presenca/instance/assiduidade.db
BACKUP_DIR=/srv/presenca/backups
COOKIE_SECURE=1
TRUST_PROXY_HEADERS=1
ENABLE_LATE_SCHEDULER=0
ENABLE_BACKUP_SCHEDULER=0
```

Crie as pastas de dados e atribua permissões de escrita ao utilizador que executa a aplicação. A base SQLite e os backups devem ficar em volumes persistentes e fora do repositório Git.

Execute o servidor WSGI, por exemplo:

```bash
gunicorn --workers 2 --bind 127.0.0.1:8000 wsgi:application
```

Execute também uma única instância do agendador para atrasos e backups, conforme a configuração pretendida:

```bash
ENABLE_BACKUP_SCHEDULER=1 BACKUP_TIME=02:00 python late_scheduler.py
```

O backend deve ser exposto com HTTPS através de um domínio próprio, de preferência por Cloudflare Tunnel ou firewall que permita apenas o tráfego do proxy de confiança. Use um hostname de backend separado do hostname público do Worker. Não exponha directamente a porta Gunicorn à Internet.

## 2. Configurar o Cloudflare

No projecto Workers Builds:
1. Defina a raiz do projecto como a raiz deste repositório.
2. Defina o comando de deploy como `npx wrangler deploy`.
3. O comando de build Python `pip install -r requirements.txt` não é necessário para o Worker JavaScript; pode deixar o campo Build command vazio. As dependências Python são instaladas no servidor Flask, não no Worker.
4. Confirme que o Wrangler lê o `wrangler.toml` da raiz.

Depois de criar o Worker, configure o secret com a origem HTTPS do backend (sem caminhos, parâmetros ou barra final):

```bash
npx wrangler secret put PRESENCA_BACKEND_URL
```

Quando solicitado, introduza, por exemplo, `https://backend.exemplo.co.mz`. Este deve ser o endereço do servidor Flask, não o endereço público do Worker.

Também pode criar o secret em Worker → Settings → Variables and Secrets. O nome tem de ser exactamente `PRESENCA_BACKEND_URL`.

## 3. Verificar a publicação

Abra:
- `https://SEU-WORKER/__edge-health` — deve devolver JSON com `"status": "ok"`;
- `https://SEU-WORKER/login` — deve abrir a aplicação Flask quando o backend estiver configurado e acessível.

Se receber HTTP 503, falta configurar o secret. Se receber HTTP 502, o Worker não consegue contactar o backend. Verifique o DNS, o túnel, HTTPS e se Gunicorn está em execução.

## Limite arquitectural

Para executar todo o sistema dentro da infraestrutura Cloudflare sem um servidor Flask, seria necessário desenvolver uma edição diferente: reescrever o backend para Workers e migrar as operações de persistência de SQLite local para uma base compatível com Cloudflare, como D1. Este repositório não faz essa migração e não deve anunciar o deploy do Worker como se a aplicação completa estivesse alojada na Cloudflare.
