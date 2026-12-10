# Publicar o PRESENÇA+ no GitHub

## Repositório recomendado

- Nome: `PRESENCA-PLUS`
- Visibilidade recomendada: **Private**
- Branch principal: `main`

## Antes de publicar

O repositório deve conter apenas o código-fonte e a documentação. Não envie:

- `.env`
- `instance/`
- `*.db`, `*.sqlite` ou `*.sqlite3`
- `backups/`
- `.venv/`

O ficheiro `.gitignore` já exclui esses caminhos.

## Criar o repositório

1. Entre em https://github.com/new com a conta proprietária do projecto.
2. Defina o nome `PRESENCA-PLUS`.
3. Seleccione **Private**.
4. Não seleccione a criação automática de README, `.gitignore` ou licença, para deixar o repositório vazio.
5. Crie o repositório.

Depois disso, faça upload dos ficheiros desta pasta para a branch `main` ou partilhe o endereço do repositório para completar a publicação através da integração GitHub disponível.

## O que não deve ser publicado

A base de dados e os backups são dados operacionais locais. O GitHub é apenas para controlo de versões do código; nunca deve ser utilizado como armazenamento da base de dados SQLite.
