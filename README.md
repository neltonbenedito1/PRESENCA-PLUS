# PRESENÇA+ — Gestão de Assiduidade

Aplicação web local para controlo de funcionários, assiduidade, faltas, horários, turnos, permissões, notificações, relatórios, API e backups.

## Base de dados local (sem fornecedor externo)

A aplicação usa **SQLite**, guardado por padrão em `instance/assiduidade.db`. Não depende de Cloudflare D1, PostgreSQL, Firebase, Supabase, serviços de base de dados na nuvem ou qualquer conta externa. O ficheiro é criado automaticamente na primeira execução.

Para escolher outro caminho local, defina `DATABASE_PATH` no ambiente (ex.: `D:/Dados/PRESENCA+/assiduidade.db` no Windows ou `/srv/presenca/assiduidade.db` no Linux). A configuração `DATABASE_URL` não é utilizada. O GitHub guarda apenas o código; o ficheiro de dados não deve ser enviado para o repositório.

**Cloudflare:** esta edição não executa o Flask nem guarda o SQLite dentro de Workers/Pages. O repositório inclui um Worker Wrangler que publica os ficheiros de `static/` e encaminha os pedidos para o backend Flask. O backend continua a correr num computador/servidor com disco persistente e a base SQLite local. Consulte [CLOUDFLARE.md](CLOUDFLARE.md) antes de configurar o deploy.

Os backups são ficheiros SQLite locais, por padrão em `instance/backups`. Para resiliência, copie esses ficheiros para outro disco ou NAS sob seu controlo.

## Requisitos

- Python 3.10 ou superior.
- Windows, Linux ou macOS.
- Acesso de escrita à pasta `instance/`.

## Instalação no Windows

1. Extraia o projecto.
2. Execute `run_windows.bat`.
3. Na primeira execução, o script cria o ambiente virtual, instala as dependências e copia `.env.example` para `.env`.
4. Edite `.env` e substitua `SECRET_KEY` por uma chave forte.
5. Abra `http://127.0.0.1:5000/setup` e crie o primeiro Administrador.

Também pode instalar manualmente:

```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python app.py
```

## Instalação no Linux

```bash
chmod +x run_linux.sh run_scheduler_linux.sh
./run_linux.sh
```

Aceda a `http://127.0.0.1:5000/setup` e crie o primeiro Administrador.

## Tarefas automáticas

Para verificação contínua de atrasos e backups diários, mantenha o agendador em execução. Abra um segundo terminal e execute:

- Windows: `run_scheduler_windows.bat`
- Linux: `./run_scheduler_linux.sh`

O agendador verifica atrasos a cada minuto e, com `ENABLE_BACKUP_SCHEDULER=1`, cria backups à hora definida por `BACKUP_TIME` (por padrão, 02:00, hora de Maputo).

Quando utilizar Gunicorn com vários workers, defina `ENABLE_LATE_SCHEDULER=0` no processo web e execute apenas uma instância de `late_scheduler.py`. Exemplo Linux:

```bash
ENABLE_LATE_SCHEDULER=0 gunicorn --workers 2 --bind 127.0.0.1:8000 wsgi:application
```

O servidor de desenvolvimento (`python app.py`) deve ser usado apenas localmente. Para acesso pela rede, configure um servidor próprio e HTTPS.

## Funcionalidades

- Um único Administrador e transferência controlada do cargo.
- Gestão de utilizadores com permissões por módulo: R (leitura), W (escrita) e D (eliminação).
- Funcionários arquiváveis e restauráveis, sem eliminação física.
- Departamentos, assiduidade, faltas e justificações.
- Configuração de horas de entrada/saída e tolerância.
- Turnos rotativos e nocturnos.
- Calendário e filtros nos módulos.
- Notificações internas e suporte opcional a Web Push.
- Relatórios CSV, XLSX e PDF.
- API móvel com tokens Bearer revogáveis.
- Backups locais SQLite e retenção automática.
- Registo de auditoria.

## Notificações

As notificações internas são guardadas na mesma base SQLite e funcionam sem contas externas. O suporte Web Push do navegador é opcional e requer chaves VAPID, HTTPS e o serviço de push do navegador. Se não configurar VAPID, as notificações permanecem disponíveis dentro da aplicação. Não há integração obrigatória com Telegram, SMTP, Firebase ou outros serviços.

## Segurança

- Gere uma `SECRET_KEY` forte e mantenha-a fora do Git. No servidor Linux, use `bash scripts/configure_flask_production.sh` para configurar o ambiente de produção sem revelar a chave.
- Não publique `.env`, base de dados, dados pessoais ou backups.
- Use `COOKIE_SECURE=1` quando a aplicação estiver atrás de HTTPS.
- Restrinja a porta do servidor à rede necessária e utilize firewall.
- Faça backups regulares e teste a restauração.
- A pasta de dados e backups está excluída pelo `.gitignore`.

## Estrutura principal

```text
PRESENCA_PLUS/
├── app.py
├── wsgi.py
├── late_scheduler.py
├── requirements.txt
├── .env.example
├── templates/
├── static/
└── instance/          # criada automaticamente; não entra no Git
    ├── assiduidade.db
    └── backups/
```

## Licenciamento

Defina aqui a licença de distribuição pretendida antes de tornar o repositório público.
