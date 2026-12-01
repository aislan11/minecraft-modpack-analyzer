# Minecraft Modpack Analyzer (MCA)

*Read in English: [README.md](README.md)*

O MCA lê logs e crash reports do Minecraft e explica **por que** o jogo com mods
crashou: dependências faltando, versão errada do Java, falta de memória, falhas
de mixin, mods duplicados, crashes no driver de vídeo e mais. Ele aponta os mods
envolvidos **somente quando os logs trazem evidência**, e deixa claro quando um
resultado é apenas uma hipótese.

* Funciona com **Forge, NeoForge, Fabric** e (parcialmente) **Quilt**, do
  Minecraft 1.12.2 ao 1.21.x.
* Roda **totalmente offline**. Nada é enviado. Sem telemetria.
* Gera relatórios em **HTML, Markdown e JSON** para compartilhar, com nomes de
  usuário, nome do jogador e tokens **ocultados por padrão**.
* Só usa a biblioteca padrão do Python: **nenhuma dependência externa**.

> Situação: primeira versão pública (0.1.0, alfa). As regras de diagnóstico se
> baseiam em padrões e cobrem falhas comuns. Veja
> [docs/DIAGNOSTIC_RULES.md](docs/DIAGNOSTIC_RULES.md) para saber exatamente o que
> é detectado e [Limitações](#limitações) para o que não é.

## Usar sem instalar nada

**Abra o app: https://aislan11.github.io/minecraft-modpack-analyzer/**

Solte a pasta da instância (ou um `latest.log`, crash report ou `hs_err_pid`)
na página e ela mostra na hora o culpado mais provável: mod, Java, memória,
textura, driver... Tudo roda no seu navegador: os arquivos não são enviados, e
os `.jar` só são abertos para ler os metadados.

Sem internet: baixe o `MCA-Analisador.html` da
[última release](https://github.com/aislan11/minecraft-modpack-analyzer/releases/latest)
e dê dois cliques. É o app inteiro num arquivo só.

## Instalação (linha de comando)

O MCA precisa do **Python 3.11 ou mais novo**. Ainda não está no PyPI, então
instale pelo GitHub. Com o [pipx](https://pipx.pypa.io/) (recomendado, fica
isolado de outras ferramentas Python):

```bash
pipx install git+https://github.com/aislan11/minecraft-modpack-analyzer.git
```

Ou com o pip (precisa do Git instalado):

```bash
python -m pip install git+https://github.com/aislan11/minecraft-modpack-analyzer.git
```

Ou a partir de uma cópia local:

```bash
git clone https://github.com/aislan11/minecraft-modpack-analyzer.git
cd minecraft-modpack-analyzer
python -m pip install .
```

No Windows, se `python` não for encontrado, use `py -3`. Se o comando `mca`
não for encontrado depois de instalar, rode `python -m modpack_analyzer` com
os mesmos argumentos, ou `pipx ensurepath` se usou o pipx.

## Uso

```bash
mca analyze ./latest.log                          # um arquivo de log
mca analyze ./crash-reports/                      # os 3 crash reports mais recentes
mca analyze ./crash-reports/ --all-crash-reports  # todos os crash reports
mca analyze ~/.minecraft --format html            # pasta inteira do jogo, só HTML
mca analyze ./latest.log --output ./relatorios/   # escolher a pasta do relatório
mca analyze ./latest.log --no-report              # só o resumo no terminal
mca rules                                         # listar as regras
mca version
```

O que você pode passar para `mca analyze`:

| Entrada | O que o MCA lê |
| --- | --- |
| `latest.log`, `debug.log`, `*.log.gz` | o log |
| `crash-*.txt` | o crash report |
| `hs_err_pid*.log` | o log de erro fatal da JVM (crashes nativos, de driver) |
| pasta `crash-reports/` | os crash reports mais recentes |
| pasta `mods/` | só os metadados dos mods (duplicados, donos de mixins) |
| pasta do jogo ou da instância (`.minecraft`, instância do Prism/MultiMC/CurseForge) | `logs/latest.log`, crash reports recentes, `hs_err_pid*.log` recentes e a pasta `mods/` |
| qualquer outra pasta (por exemplo logs que alguém te mandou) | até 20 arquivos `*.log`, `*.txt` e `*.log.gz` dentro dela |

Opções principais: `--format` (`html`, `md`, `json` ou `all`), `--output`
(pasta, padrão `./mca-report`), `--no-report`, `--no-redact` (mantém caminhos e
nomes; não compartilhe esse relatório), `--all-crash-reports`, `--no-mods-scan`,
`--max-size` (MiB lidos por log; arquivos maiores são lidos a partir do final),
`--top`, `--quiet`, `--no-color`. Use `mca analyze --help` para a lista completa.

Códigos de saída: `0` análise concluída (mesmo com problemas encontrados), `2`
entrada ou uso inválido, `1` erro interno.

### Onde ficam meus logs?

* Launcher oficial: `.minecraft/logs/latest.log` e `.minecraft/crash-reports/`
  (Windows: `%APPDATA%\.minecraft`).
* Prism Launcher / MultiMC: `instances/<nome>/.minecraft/` (ou `minecraft/`).
* App da CurseForge: `curseforge/minecraft/Instances/<nome>/`.

Passar a pasta da instância costuma ser o mais fácil.

## Como ler o relatório

Abra o `report.html` em qualquer navegador. É uma página única em tema escuro,
com barra de navegação, filtro de resultados por severidade/status (sem
JavaScript, funciona offline), o ambiente na lateral e resultados recolhíveis
com suas evidências. O `report.md` tem o mesmo conteúdo para issues do GitHub ou
Discord, e o `report.json` é para ferramentas. O texto dos relatórios é em
inglês.

Cada resultado tem:

* **Severidade**: `critical`, `high`, `medium`, `low` ou `informational`.
* **Confiança**: quanto a evidência sustenta o resultado (`high`, `medium`, `low`).
* **Status**: `confirmed` quando o jogo, o loader ou o Java disseram o problema
  diretamente; `hypothesis` quando o MCA deduziu.
* **Componente suspeito**: um ID de mod, o Java, o driver de vídeo etc.
* **Evidência**: as linhas exatas do log (com arquivo e número da linha).
* **Passos recomendados**: o que tentar, em ordem.

Um mod que aparece num stack trace **não é automaticamente culpado**: ele estava
rodando quando o crash aconteceu e pode ter recebido dados ruins de outro mod.
O MCA apresenta esses casos como hipóteses.

## Privacidade

O MCA processa os arquivos localmente, nunca abre conexões de rede e nunca
executa arquivos do modpack. Os jars são abertos apenas como ZIP para ler
pequenos arquivos de metadados; nada é extraído. Os relatórios ocultam nomes de
usuário em caminhos, nome do jogador, tokens de sessão, UUIDs, e-mails e
endereços de servidor. A ocultação é feita com o melhor esforço possível:
**sempre revise o relatório antes de publicá-lo**. Detalhes (em inglês):
[docs/PRIVACY.md](docs/PRIVACY.md).

## Limitações

* A detecção se baseia em padrões. Mensagens que mudam de texto entre versões
  do loader podem não ser reconhecidas; crashes desconhecidos caem num resultado
  genérico que mostra a exceção raiz.
* O suporte ao Quilt é parcial.
* Os requisitos de Java só são verificados para o Minecraft 1.12 a 1.21.x.
* Configs de mixin só são ligadas ao mod com certeza quando a pasta `mods` é
  analisada; senão o dono é deduzido pelo nome e marcado como não verificado.
* Logs do Bedrock Edition não são suportados.
* Mensagens de mods traduzidas (fora do inglês) não são reconhecidas.

## Como contribuir

Relatos de bug com logs anonimizados, novas regras e correções são bem-vindos.
Leia o [CONTRIBUTING.md](CONTRIBUTING.md) antes; problemas de segurança seguem o
[SECURITY.md](SECURITY.md). Todos devem seguir o
[Código de Conduta](CODE_OF_CONDUCT.md). Issues e pull requests podem ser
escritos em português ou inglês.

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

## Versionamento

O MCA segue o [Versionamento Semântico](https://semver.org/lang/pt-BR/). Antes
da 1.0.0, versões menores podem mudar a CLI ou o JSON; tudo fica registrado no
[CHANGELOG.md](CHANGELOG.md).

## Licença

[MIT](LICENSE). Minecraft é marca registrada da Mojang Synergies AB; este
projeto não tem ligação com a Mojang, a Microsoft ou os projetos de mod loaders.
