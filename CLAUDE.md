# Regras de Git do SolarVision

Siga estas regras sempre que criar branch, fazer commit, abrir pull request ou publicar versão neste repositório. Elas valem para qualquer contribuição, sem exceção.

## 1. Branches fixas

| Branch | Papel | Ambiente |
|---|---|---|
| `main` | Produção. Só recebe merge de `qa` ou de `hotfix/*` | solarvision-senai.vercel.app |
| `qa` | Release em QA. Só recebe merge de `develop` | solarvision-senai-qa.vercel.app |
| `develop` | Integração. Recebe os PRs de trabalho; testes e build rodam a cada PR | sem URL fixa |

Nunca faça commit direto em `main`, `qa` ou `develop`. Todo trabalho entra por pull request.

## 2. Branches de trabalho

- Saem sempre da `develop` atualizada (`git checkout develop && git pull` antes de criar).
- Voltam para a `develop` por pull request.
- Nome: `<tipo>/<descricao-curta-em-kebab-case>`, em português, sem acento, sem espaço.
  - Tipos de branch: `feat/`, `fix/`, `chore/`, `docs/`, `refactor/`, `test/`, `style/`, `perf/`, `ci/`.
  - Exemplos: `feat/mapa-calor`, `fix/coordenadas-google-maps`, `chore/atualiza-dependencias`.
- Cada PR abre um preview na Vercel (uma URL por PR).

## 3. Hotfix

- Só para correção urgente em produção.
- Sai da `main`: `hotfix/<descricao-curta>`.
- Volta para a `main` por PR. Depois do merge, a `main` ganha tag de patch (ex.: `v1.0.0` vira `v1.0.1`).
- Em seguida, a mesma correção é levada para a `develop` (merge da `main` ou PR da hotfix para a `develop`), para não se perder na próxima release.

## 4. Fluxo de release

1. **feature → develop (pull request):** revisão de código; o GitHub Actions roda testes e build; a Vercel abre um preview. Só faz merge com tudo verde.
2. **develop → qa (release em QA):** aplica as migrations do Supabase, roda o teste de ponta a ponta e publica no QA.
3. **qa → main (versão publicada):** a Vercel publica em produção, a `main` recebe tag de versão e a `qa` é mesclada de volta na `develop`.
4. **hotfix → main (correção urgente):** conforme a seção 3.

Tags seguem SemVer com prefixo `v`: `vMAJOR.MINOR.PATCH`. Release nova sobe MINOR (ou MAJOR se quebrar compatibilidade); hotfix sobe PATCH.

## 5. Commits (Conventional Commits)

Formato: `<tipo>(<escopo>): <descrição>`

- Descrição em português, no imperativo ou descritiva, minúscula, sem ponto final, até ~72 caracteres.
- Corpo opcional, separado por linha em branco, explicando o porquê quando não for óbvio.

Tipos permitidos:

| Tipo | Uso |
|---|---|
| `feat` | funcionalidade nova |
| `fix` | correção de bug |
| `chore` | manutenção, configs, dependências, arquivos de evidência |
| `docs` | documentação apenas |
| `refactor` | muda código sem mudar comportamento |
| `style` | visual/formatação, sem mudar lógica |
| `test` | cria ou ajusta testes |
| `perf` | melhoria de desempenho |
| `ci` | GitHub Actions, pipelines de deploy |
| `build` | build, empacotamento, Docker |
| `revert` | desfaz commit anterior |

Escopos usam a área do projeto: `frontend`, `backend`, `springboot`, `supabase`, `datalake`, `pipeline`, `gerador`, `explorador`, `workflows`, `docs`. Use um escopo novo só quando nenhum desses servir.

Mudança que quebra compatibilidade: `feat(escopo)!: ...` e rodapé `BREAKING CHANGE: ...`.

## 6. Divisão dos commits

- Um commit por mudança lógica, agrupado por área. Não misture `frontend`, `backend` e `supabase` no mesmo commit.
- Separe tipos diferentes: código novo (`feat`), testes (`test`), documentação (`docs`) e ajustes de config (`chore`) vão em commits distintos.
- Migration do Supabase vai em commit próprio, antes do código que depende dela.
- Cada commit deve deixar o projeto compilando.
- Use `git add <arquivos>` específicos; nunca `git add .` sem conferir o `git status`.
- Não commite dados locais nem segredos (`postgres-data/`, `.env`, credenciais).

## 7. Proibições

- **Sem assinatura de IA:** nunca adicione `Co-Authored-By: Claude`, "Generated with Claude Code", menção a Claude/Anthropic ou qualquer rodapé de autoria automática em commits, PRs, tags ou comentários. O autor é só o usuário do git configurado.
- **Sem travessão longo:** nunca use em dash nem en dash (os traços longos U+2014 e U+2013) em mensagens de commit, títulos e descrições de PR, nomes de branch, tags ou documentação. Use vírgula, dois-pontos, parênteses ou hífen simples `-`.
- Sem `--no-verify`, sem `push --force` em `main`, `qa` ou `develop`.
- Sem commit ou push sem o usuário pedir.

## 8. Pull requests

- Título no mesmo formato do commit: `<tipo>(<escopo>): <descrição>`.
- Base correta: trabalho vai para `develop`; release `develop → qa`; publicação `qa → main`; hotfix para `main`.
- Descrição com: o que mudou, por quê, como testar e link do preview da Vercel quando houver.
- Sem travessão longo e sem assinatura de IA na descrição.

## 9. Antes de agir, confira

1. Estou na branch certa e ela saiu da base certa?
2. O nome da branch segue `<tipo>/<descricao>`?
3. Cada commit tem um tipo, um escopo e uma área só?
4. Tem algum travessão longo no texto? Troque por vírgula, dois-pontos ou hífen.
5. Tem alguma assinatura de Claude/IA? Remova.
