# PRESENÇA+ — Versão local SQLite

## Alterações

- A aplicação utiliza exclusivamente SQLite em ficheiro local, por padrão `instance/assiduidade.db`.
- Removida a dependência configurável de `DATABASE_URL` e as rotas de migração PostgreSQL.
- Backups automáticos e manuais ficam em disco local, por padrão `instance/backups`.
- Removidas integrações Telegram e SMTP; notificações internas funcionam na base de dados local.
- Mantido suporte opcional a Web Push, que depende do serviço de entrega do navegador, sem exigir um fornecedor de base de dados.
- Acrescentados `wsgi.py`, scripts de inicialização Windows/Linux e scripts para o agendador.
- `.gitignore` protege `.env`, dados SQLite, ambiente virtual e backups.

## Funcionalidades da plataforma preservadas

- Permissões individuais RWD e controlo dos módulos visíveis.
- Um único Administrador e transferência de privilégios com invalidação de sessões.
- Funcionários arquiváveis/restauráveis.
- Configurações de assiduidade, tolerância e tratamento de justificações.
- Turnos rotativos e nocturnos, calendário e filtros.
- Notificações internas, suporte opcional a Push, relatórios, API móvel e backups.

## Dados e privacidade

A base de dados, notificações, tokens e auditoria permanecem no ficheiro SQLite local. Não é criada nem utilizada qualquer base de dados hospedada por terceiros.
