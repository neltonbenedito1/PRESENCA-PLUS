# PRESENÇA+ — Gestão de Assiduidade

Aplicação web de controlo de funcionários, assiduidade, faltas, horários, turnos, permissões, notificações, relatórios, API móvel e backups.

## Publicação integral no Cloudflare

A edição Cloudflare corre num Python Worker com o nome `presenca`, preservando o endereço https://presenca.neltonbenedito1.workers.dev. Usa D1 como base de dados persistente e R2 para guardar backups. Não precisa de VPS, Gunicorn, servidor Flask externo, PostgreSQL, Firebase ou Supabase.

- Python Worker: executa o Flask e as rotas web/API.
- D1: guarda contas, funcionários, presenças, faltas, turnos, permissões, auditoria, notificações, tokens e configurações.
- R2: guarda backups JSON exportados pela aplicação.
- Workers Static Assets: disponibiliza os templates e os ficheiros da pasta static/.
- Cron Triggers: verifica atrasos a cada minuto e cria backup diário às 02:00 de Maputo.

O wrangler.toml declara os bindings DB, BACKUPS e ASSETS. A Cloudflare pode provisionar os recursos declarados no primeiro deploy. A chave de sessão Flask é gerada automaticamente na primeira execução e guardada na tabela interna _presenca_meta do D1.

Consulte CLOUDFLARE.md para os comandos de Workers Builds e desenvolvimento local.

### Importante sobre dados antigos

A base D1 será criada vazia na primeira publicação. O ficheiro SQLite local anterior não está no repositório e não pode ser migrado automaticamente sem acesso ao próprio ficheiro. Exporte os dados antigos antes de eliminar ou desligar o servidor onde estejam guardados.

## Primeiro acesso

Depois da publicação, abra o endereço do Worker e aceda a /setup para criar a conta inicial de Administrador. A aplicação cria automaticamente as tabelas D1 e as configurações padrão.

## Execução local com SQLite

A versão local continua disponível para Windows, Linux e macOS e guarda os dados em instance/assiduidade.db.

Requisitos: Python 3.10 ou superior.

### Windows

1. Extraia o projecto.
2. Execute run_windows.bat.
3. Na primeira execução, o script cria o ambiente virtual e instala as dependências.
4. Abra http://127.0.0.1:5000/setup e crie o primeiro Administrador.

### Linux

~~~bash
chmod +x run_linux.sh run_scheduler_linux.sh
./run_linux.sh
~~~

Depois, abra http://127.0.0.1:5000/setup.

## Funcionalidades

- Gestão de utilizadores com permissões por módulo (leitura, escrita e eliminação).
- Funcionários arquiváveis e restauráveis, sem eliminação física.
- Departamentos, assiduidade, faltas e justificações.
- Configuração de horas de entrada/saída e tolerância.
- Turnos rotativos e nocturnos.
- Calendário e filtros.
- Notificações internas e suporte opcional a Web Push na edição local.
- Relatórios CSV, XLSX e PDF.
- API móvel com tokens Bearer revogáveis.
- Backups locais SQLite ou backups JSON no Cloudflare R2.
- Registo de auditoria.

## Segurança

- As sessões usam cookies HttpOnly, SameSite=Lax e Secure em produção.
- A chave de sessão Cloudflare é gerada e persistida automaticamente em D1.
- Não guarde bases de dados locais, backups ou ficheiros .env no GitHub.
- Os endpoints administrativos continuam protegidos pelo login, CSRF e permissões por módulo.

## Licenciamento

Defina aqui a licença de distribuição pretendida antes de tornar o repositório público.
