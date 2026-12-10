# PRESENÇA+ — Deploy no Cloudflare Workers

## Arquitectura

Esta edição executa a aplicação Flask dentro de um Python Worker, sem backend Flask externo.

| Componente | Função |
|---|---|
| Python Worker + WSGI | Executa as páginas Flask, autenticação e API móvel |
| D1 (binding DB) | Base de dados relacional persistente para todos os registos da aplicação |
| R2 (binding BACKUPS) | Armazena backups JSON gerados pela aplicação |
| Static Assets (binding ASSETS) | Serve os templates Jinja e os ficheiros da pasta static/ |
| Cron Triggers | Verificação de atrasos a cada minuto e backup diário às 02:00 de Maputo |

A publicação não usa PRESENCA_BACKEND_URL, Gunicorn, VPS, servidor externo, nem uma base de dados de terceiros. D1 e R2 são serviços nativos da Cloudflare.

## Workers Builds ligados ao GitHub

O nome do Worker tem de ser presenca para coincidir com o endereço que já utilizas: https://presenca.neltonbenedito1.workers.dev. Se o nome for diferente, Wrangler publica noutro endereço e o Worker antigo continua a responder no URL anterior.

O repositório contém package.json com um comando de deploy auto-suficiente. Configure:

- Build command: deixe vazio.
- Deploy command: npm run deploy.
- Root directory: raiz do repositório.

O comando npm run deploy instala as dependências Python, prepara automaticamente cloudflare/site_assets/ e usa Pywrangler para empacotar e publicar o Worker. Não configure um build separado, para evitar repetir o mesmo trabalho.

Nota sobre a ligação que já existe: as definições de Build/Deploy ficam guardadas no painel Workers Builds, não no GitHub nem no wrangler.toml. No painel, abra Workers & Pages → presenca → Settings → Builds. Defina o Deploy command como `npm run deploy`, deixe o Build command vazio, seleccione a branch `main` como production branch e guarde. Não defina `PRESENCA_BACKEND_URL`: o backend Flask já corre dentro do Python Worker. Não é necessário criar manualmente a base D1 nem o bucket R2; o provisionamento é feito pelo deploy conforme os bindings declarados.

## Recursos e dados

O wrangler.toml declara:
- D1: binding DB, base com nome presenca-plus-db, sem ID fixo no repositório para permitir provisionamento na conta ligada.
- R2: binding BACKUPS, provisionado para guardar backups.
- Assets: cloudflare/site_assets, gerado no build.

O primeiro pedido cria as tabelas D1, a configuração padrão e a chave de sessão Flask. A chave é criada uma vez e fica guardada na tabela interna _presenca_meta; não é necessário adicionar um secret manual.

Os dados não ficam no browser do visitante. Ficam numa base D1 partilhada do projecto, para que todos os utilizadores autorizados vejam os mesmos registos em qualquer dispositivo.

## Tarefas agendadas

- * * * * *: executa a verificação automática de atrasos a cada minuto.
- 0 0 * * *: cria um backup diário no R2. A hora corresponde a 02:00 em Moçambique (UTC+2).

Os Cron Triggers da Cloudflare usam UTC. As notificações internas são armazenadas no D1. Web Push externo permanece opcional e não é necessário para o funcionamento principal.

## Desenvolvimento e testes locais

Instale uv e Node.js.

~~~bash
uv sync --group dev
uv run python scripts/build_cloudflare_assets.py
uv run pywrangler dev
~~~

O Wrangler executa localmente com bindings simulados/persistentes para desenvolvimento. Para publicar manualmente:

~~~bash
npm run deploy
~~~

Para verificar apenas o edge health após publicar, abra:

~~~text
https://SEU-WORKER/__edge-health
~~~

A resposta deve indicar `status: ok`, `runtime: python-workers`, `worker: presenca` e `database: connected`. Este endpoint permite confirmar que o endereço está a servir o novo Python Worker e não o gateway JavaScript antigo.

## Base de dados e limitações

O D1 é SQLite gerido pela Cloudflare, mas não é um ficheiro SQLite gravado no disco do Worker. Workers são ambientes sem disco persistente partilhado; D1 é o armazenamento persistente apropriado para os dados comuns do site.

A integração ORM usa o pacote sqlalchemy-cloudflare-d1 para ligar SQLAlchemy ao binding D1. O driver D1 não oferece transacções SQL tradicionais: cada instrução é persistida individualmente. Por isso, operações que alteram várias tabelas não têm a mesma atomicidade de uma transacção SQLite local. Faça testes de aceitação com os fluxos administrativos antes de usar em produção.

A aplicação cria o esquema na primeira execução. Alterações futuras ao modelo de dados devem ser acompanhadas por migrações D1 controladas. O ficheiro SQLite da instalação antiga não é transferido automaticamente para o D1; é necessário exportá-lo a partir do servidor de origem antes de o desligar.
