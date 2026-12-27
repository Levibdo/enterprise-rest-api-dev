# Desenvolvimento da API comercial

## Fluxo de trabalho

- Leia o [contrato](docs/requirements.md) antes de alterar o comportamento. Preserve o trabalho local e trate uma mudança por vez.
- Antes de versionar alterações, configure localmente a identidade noreply confirmada do GitHub. Confira silenciosamente os endereços efetivos de autor e committer com `git var GIT_AUTHOR_IDENT` e `git var GIT_COMMITTER_IDENT` comparados ao valor confirmado. Interrompa se houver dúvida ou divergência. Nunca imprima endereços pessoais.
- Revise as diferenças e execute `git diff --check`. Preserve integralmente a licença MIT. Não publique sem aprovação explícita.
- Registre decisões, arquivos, comandos reproduzíveis, testes reais, simulações, limitações e pendências na documentação do projeto.

## Ambiente e segurança

- Preserve compatibilidade com Linux Mint 22.2 e Python 3.12 em ambiente virtual ou Docker. Não use sudo, apt ou instalações globais. Declare dependências quando a etapa exigir implementação.
- Use Docker Compose exclusivo, API apenas em loopback e PostgreSQL em rede interna sem portas publicadas. Nunca use ou modifique o PostgreSQL do host. Isole testes em projetos, bancos, redes e volumes próprios. Não interrompa outros projetos, remova volumes ou execute limpezas globais.
- Use apenas dados fictícios. Mantenha segredos fora do código, Git, contexto de build e logs. Não registre corpos sensíveis, tokens, cabeçalhos de autorização, senhas ou hashes. Preserve a verificação TLS.

## Qualidade

Documente em português e use identificadores técnicos em inglês. Preserve a precisão decimal, o histórico de preços, a autorização por perfil e a atomicidade. Confira exemplos por cálculo independente. Nas etapas de implementação, teste sucesso, limites, conflitos, concorrência e rollback conforme o escopo. Para correções, reproduza a falha e acrescente teste de regressão.
