# Documentação Técnica — OWPick (Overwatch Best Picks)

---

## Visão Geral

### Objetivo do Projeto

OWPick é uma ferramenta desktop para jogadores de **Overwatch** que automatiza a recomendação de heróis durante a fase de escolha de personagem. O sistema captura a tela do jogo, identifica os heróis presentes na tela de seleção (aliados e inimigos) por comparação de imagem, identifica o mapa atual via OCR e, com base em planilhas de counters/sinergias e dados de meta por mapa, gera um ranking dos melhores heróis que o usuário pode jogar naquela partida.

### Funcionalidades Principais

- Captura automática da tela de seleção de heróis via hotkey global **configurável** (padrão `TAB+1`; opção 5 do menu captura uma nova combinação em tempo real e persiste em `settings.json`)
- **Captura da janela do jogo** (multi-monitor / modo janela): localiza a janela do Overwatch via Win32 (`ctypes`/user32) e captura o retângulo do cliente; sem a janela, cai para o monitor primário. **Compatível apenas com resolução 16:9** (sem ultrawide/21:9)
- Identificação de heróis por template matching com deslizamento vertical (`cv2.matchTemplate`, `TM_CCOEFF_NORMED` — correlação de média zero, robusta a brilho/HDR/highlight), com **limiar de confiança** por slot: slot cujo melhor score fica acima do limiar vira "não identificado" e é excluído das somas de counter/sinergia
- **5v5 e 6v6 com detecção automática**: o formato é lido na própria captura (geometria da scoreboard) e define os slots, a role de cada um, o tamanho dos retratos e a região do nome do herói do jogador. Ver [`infra/format_detect.py`](#infraformat_detectpy)
- **Suporte aos bans do modo Competitivo**: identifica os heróis banidos nos 5 slots de ban e os remove automaticamente do ranking (mesmo tratamento dos heróis já presentes no time). Os bans usam um banco de templates dedicado (`assets/heroes/bans/`, ícones 3D oficiais — arte diferente dos retratos do lineup) e matching direto, sem janela deslizante
- Identificação automática do mapa via OCR (Tesseract embutido) + fuzzy match
- **Detecção automática da role do jogador no TAB+1**: após a captura, o pipeline lê o **nome do herói que o jogador está usando** (exibido na scoreboard, logo abaixo do retrato) por OCR + fuzzy match contra `HEROES_ROLES` e usa a role desse herói em **todo o pipeline** (recorte do lineup, favoritos e ranking). **Fallback**: se o herói não for identificado com confiança, mantém a role escolhida manualmente (`Roles.txt`) — detecção automática primeiro, role manual como fallback
- Suporte a múltiplas resoluções de tela: 720p e 2K com escalonamento automático; resoluções intermediárias (1080p) interpoladas
- **Escolha automática do banco de templates do lineup pelo TAMANHO do retrato** (não pela resolução da tela): retratos maiores usam o banco 2K (maior qualidade), menores usam 720p
- Cálculo de pontuação baseado em:
  - **MetaStrength** (`m_scaled`): desempenho estatístico do herói no mapa atual (z-score da winrate **bruta por role**, atenuado pela confiança da pickrate)
  - **Counter score** (`T_ctr`): quão bem o herói countera os inimigos, com ponderação por ameaça
  - **Sinergia score** (`T_syn`): quão bem o herói sinergiza com os aliados
  - **Regra de dupla** (`DUO`): a dupla de DPS do seu time ganha ou perde prioridade conforme o **tank inimigo** (classes de DPS, regras por tank e o trio com a Zenyatta, em `data/dps_duo_rules.json`)
- **Threat weighting**: pondera automaticamente inimigos mais perigosos (counters, meta no mapa, sinergia do time inimigo e, jogando de Suporte/Tank, a dupla de DPS aliada contra o tank inimigo)
- Exibição do ranking de ameaças inimigas antes do ranking de heróis
- Gerenciamento de heróis favoritos por função (DPS, Suporte, Tank, Fila Aberta)
- **Settings único e validado** (`settings.json` em `%APPDATA%\OWPick`): hotkey, idioma, debug, preset de pesos, overrides avançados de calibração, perfis
- **Presets de pesos do modelo** ("Equilibrado" = atual, "Counter-first", "Meta-first", "Conforto+") + modo avançado (`custom_weights`); trocáveis pela **opção 8 do menu**, com a escolha **vinculada ao perfil ativo**
- **Atualização de stats de meta por download** (opção 4): baixa o `stats_inputs.csv` publicado (GitHub raw) direto no app — funciona no executável **sem Playwright nem código-fonte**
- **Explicabilidade do ranking** (opção 6 do menu, persistida): "por quê" dos top-3 — qual inimigo pesou (com peso de ameaça), qual sinergia puxou, quanto o mapa influenciou
- **Console rico** (`rich`): tabela com cores por role, top-3 destacado, barras de score, painel de ameaças e spinner durante o pipeline
- **Strings de UI por idioma** (PT-BR e EN, `assets/i18n/*.json`) no padrão "o que houve + o que fazer"
- **Modo manual/simulação**: `sim mapa=Ilios inimigos=Tracer,Winston aliados=Mei` roda apenas o scoring (fuzzy match de nomes; sem captura)
- **Múltiplos perfis** (opção 7 do menu): cada perfil = role + favoritos + preset de pesos + tier de stats; troca aplicada pelos mecanismos existentes
- Sistema de **auto-atualização** via GitHub Releases: **checagem não bloqueante** no boot (thread de fundo; comando `update` ou aplicação ao fechar) e **update seguro com rollback** (backup `OWPick.old` + restauração automática se a cópia falhar)
- Empacotamento via PyInstaller (one-folder) e distribuição por **instalador único** (`OWPick Installer.exe`, Inno Setup) com atalhos, desinstalador e identidade correta na barra de tarefas (Win10/Win11)

---

## Arquitetura

### Estrutura de Pastas

```
OWPick/
├── src/owpick/              # Pacote do aplicativo — 3 camadas (core/infra/ui)
│   ├── __main__.py          # Ponto de entrada (python -m owpick / entry do exe)
│   ├── pipeline.py          # Casos de uso: run_pipeline() → RankingResult
│   ├── paths.py             # Localização dos 3 tipos de dado (app/usuário/cache) + migração
│   ├── settings.py          # Settings único tipado/validado (settings.json em %APPDATA%)
│   ├── i18n.py              # Strings de UI por idioma (assets/i18n/*.json; pt-BR/en)
│   ├── log.py               # Logging estruturado (%APPDATA%\OWPick\logs + console)
│   ├── core/                # Domínio puro — ZERO I/O
│   │   ├── heroes.py        # Heróis/mapas embutidos + normalização + build_matrix_dict
│   │   ├── resolution.py    # Escala/interpolação, banco de templates, região do mapa
│   │   ├── models.py        # Dataclasses (Hero, Lineup, BanList, CaptureResult, ...)
│   │   ├── duo.py           # Regra de dupla de DPS por tank inimigo (coluna DUO)
│   │   ├── scoring.py       # MetaStrength + threat weighting + ranking + presets (ModelWeights)
│   │   ├── team_format.py   # Formato da partida (5v5/6v6): role de cada slot, slot do jogador
│   │   └── ports.py         # Protocols (ScreenCapturer, MetaSource, MatrixSource)
│   ├── infra/               # I/O: captura, matching, OCR, dados, persistência, updater
│   │   ├── capture.py       # Screen capture (mss/janela do jogo) + recorte em memória
│   │   ├── format_detect.py # Detecção automática 5v5/6v6 + borda da tabela
│   │   ├── matching.py      # Template matching (OpenCV TM_CCOEFF_NORMED) + limiar de confiança
│   │   ├── map_detect.py    # OCR + fuzzy match do mapa (token_set_ratio + aliases por idioma)
│   │   ├── player_hero.py   # Detecção automática do herói/role do jogador (OCR do nome; reusa o OCR do mapa)
│   │   ├── ocr_backends.py  # Backends de OCR plugáveis (Tesseract padrão; Windows.Media.Ocr opcional)
│   │   ├── perf.py          # Consumo de recursos: prioridade do processo, threads/OpenCL
│   │   │                    # do OpenCV e instrumentação de tempo (só no --debug)
│   │   ├── datasource.py    # Leitura/cache das matrizes CSV, stats e layout (override de stats do usuário)
│   │   ├── validation.py    # Validação de matrizes/stats/templates na carga (aviso claro)
│   │   ├── stats_update.py  # Atualização das stats de meta pelo app (baixa o CSV publicado)
│   │   ├── storage.py       # Persistência: Roles/ALL/lineup/bans/current_map
│   │   ├── resources.py     # resource_path + identidade no Windows (AUMID/ícone)
│   │   └── updater.py       # Sistema de auto-update
│   └── ui/                  # Console — a ÚNICA camada que imprime
│       ├── console.py       # Menu, hotkey de captura, threading
│       ├── roles.py         # Menu de função (input injetável)
│       ├── favorites.py     # Menu de favoritos (input injetável)
│       ├── hotkey.py        # Hotkey configurável: detector + captura em tempo real
│       ├── sim.py           # Modo manual/simulação (scoring sem captura)
│       ├── profiles.py      # Múltiplos perfis (role+favoritos+preset+tier)
│       ├── weights.py       # Menu de troca do preset de pesos (vinculado ao perfil)
│       └── ranking_view.py  # Formatação rich do ranking (consome RankingResult)
│
├── tools/                   # Ferramentas de desenvolvimento (não empacotadas)
│   ├── coletar_stats.py     # Scraper externo (owtics.gg) → data/stats_inputs.csv (aceita destino via argv)
│   ├── coletar_stats2.py    # Scraper alternativo (site oficial da Blizzard, sem Playwright) → mesmo CSV
│   ├── coletar_stats3.py    # Coletor PUBLICADO: Blizzard (Mestre, GM, todos os ranks, outras
│   │                        # regiões) + histórico → stats_bayes → data/stats_inputs.csv
│   ├── stats_bayes.py       # Estimador bayesiano das stats por mapa (puro, numpy)
│   ├── xlsx_to_csv.py       # Converte as matrizes .xlsx (edição) → .csv (runtime)
│   ├── enemy_mult.py        # Diagnóstico de threat weight (consumidor do core)
│   └── resolucao.py         # Seletor visual de coordenadas
│
├── assets/                  # Recursos imutáveis (empacotados no bundle)
│   ├── heroes/              # Templates de imagem dos heróis
│   │   ├── 720p/dps|sup|tank/   # Retratos do lineup em 720p
│   │   ├── 2k/dps|sup|tank/     # Retratos do lineup em 2K
│   │   ├── oculto/              # Silhueta "?" de herói ainda não revelado
│   │   ├── nomes/               # Imagem dos nomes de 3 letras (D.Va, Mei, Ana)
│   │   └── bans/                # Ícones 3D oficiais (128px, pasta plana) — banco
│   │                            # dedicado dos bans; serve todas as resoluções
│   ├── ocr/                 # Tesseract OCR embutido (tesseract.exe + tessdata/)
│   ├── i18n/                # Strings de UI por idioma (pt-BR.json, en.json)
│   └── icone.ico            # Ícone do app (multi-tamanho: 16–256px)
│
├── data/                    # Dados do modelo
│   ├── synergies.csv        # Matriz de sinergias — LIDA em runtime (empacotada)
│   ├── counters.csv         # Matriz de counters — LIDA em runtime (empacotada)
│   ├── heroes ally.xlsx     # Sinergias: fonte de EDIÇÃO (NÃO empacotada; vira synergies.csv)
│   ├── heroes enemy.xlsx    # Counters: fonte de EDIÇÃO (NÃO empacotada; vira counters.csv)
│   ├── dps_duo_rules.json   # Classes de DPS + regras de dupla por tank (coluna DUO) —
│   │                        # LIDO em runtime (empacotado; editado à mão)
│   ├── layouts/
│   │   └── ow_hero_select.json  # Layout de captura versionado: slots do lineup,
│   │                            # perks, slots de ban, região do nome do herói do
│   │                            # jogador e âncoras da região do mapa
│   ├── stats_history/       # Coletas da Blizzard por patch e região (JSON) — histórico do
│   │                        # coletar_stats3 (NÃO empacotado; commitado junto com o CSV)
│   └── stats_inputs.csv     # Winrate/pickrate por mapa (fonte do MetaStrength;
│                            # override do usuário em %APPDATA%\OWPick tem prioridade)
│
├── packaging/               # Build e distribuição
│   ├── overwatch.spec       # Spec do PyInstaller (espelha assets/ e data/ no bundle)
│   ├── installer.iss        # Script do instalador (Inno Setup 6)
│   └── build.bat            # Build completo: PyInstaller → zip do updater → instalador
│
├── tests/                   # Testes pytest + fixtures golden (tests/fixtures/)
├── version.txt              # Versão local do executável (fonte única de versão)
├── version.json             # Versão remota para verificação de update
├── pyproject.toml           # Metadados, dependências (uv) e config Ruff/Pyright/Pytest
├── uv.lock                  # Lockfile de dependências (uv)
├── requirements.txt         # Referência de transição (fonte de verdade: pyproject)
│
├── dist/                    # Saídas do build (packaging/build.bat)
│   ├── OWPick/              # Build one-folder do PyInstaller
│   │   ├── OWPick.exe
│   │   └── _internal/       # DLLs, módulos Python, assets/ e data/ empacotados
│   ├── OWPick_v<versão>.zip # Pacote consumido pelo auto-updater
│   └── OWPick Installer.exe # Instalador distribuído a novos usuários
│
└── .venv/                   # Ambiente virtual Python
```

> Em execução `.py`, `infra.resources.resource_path` resolve recursos relativos
> à **raiz do repositório** (independente do CWD); no `.exe`, relativos a
> `_MEIPASS`. O `overwatch.spec` espelha `assets/` e `data/` dentro do bundle
> para que o mesmo caminho relativo funcione nos dois modos.
>
> **Regra de camadas**: `core` não importa `infra` nem `ui` (é puro, zero I/O);
> `ui` e `pipeline` compõem `infra` + `core`. Os dados (planilhas/CSV/config) e
> a captura chegam ao `core` **por parâmetro** — nunca lidos dentro dele.

**Arquivos gerados em tempo de execução** (não versionados). A localização é
resolvida por `owpick/paths.py`, que separa os **três tipos de dado** (nenhum
módulo usa mais caminho relativo/`Path.cwd()`):

*Config/dados do usuário* — `%APPDATA%\OWPick\` (preservados entre updates e
desinstalação; migrados automaticamente na primeira execução se existirem ao
lado do exe / no CWD de versões antigas):

```
settings.json     # Settings do usuário (hotkey, idioma, debug, preset de
                  # pesos, overrides avançados, perfis) — tipado e validado
Roles.txt         # Role selecionada ("DPS", "SUP", "TANK", "ALL")
ALL.txt           # Lista de todos os heróis favoritos
DPS.txt           # Favoritos DPS
SUP.txt           # Favoritos Suporte
TANK.txt          # Favoritos Tank
logs\owpick.log   # Log rotativo (2 x 1MB)
```

*Temporários/debug* — `%LOCALAPPDATA%\OWPick\cache\` (descartáveis; escritos só
no modo `--debug` ou pelos fluxos CLI standalone):

```
print\            # Recortes de tela (full.png + pastas por perk + bans/)
lineup.txt        # Heróis identificados na última captura (fluxo CLI)
bans.txt          # Heróis banidos identificados na última captura (fluxo CLI)
current_map.txt   # Mapa identificado na última captura (fluxo CLI)
```

*Aplicação (imutável)* — templates, planilhas, config e OCR, resolvidos por
`infra.resources.resource_path` (nunca gravados).

### Componentes Principais

| Camada | Módulo | Responsabilidade |
|---|---|---|
| ui | `ui/console.py` | Menu, hotkey de captura (configurável), threading, inicialização |
| ui | `ui/ranking_view.py` | Formatação rich do ranking, ameaças e explicações |
| ui | `ui/roles.py` / `ui/favorites.py` | Menus (fonte de input injetável para testes) |
| ui | `ui/hotkey.py` | Hotkey configurável: `HotkeyDetector` + captura em tempo real + menu |
| ui | `ui/sim.py` | Modo manual/simulação (`sim mapa=... inimigos=...`; só scoring) |
| ui | `ui/profiles.py` | Múltiplos perfis (salvar/trocar/remover; aplica via storage/settings) |
| app | `settings.py` | Settings único tipado/validado (`settings.json` em `%APPDATA%\OWPick`) |
| app | `i18n.py` | Strings de UI por idioma (`assets/i18n/pt-BR.json`, `en.json`) |
| app | `pipeline.py` | Casos de uso: `run_pipeline()` compõe infra + core → `RankingResult` |
| core | `core/scoring.py` | MetaStrength + threat weighting + sinergia + coluna DUO → `Recommendation` (puro) |
| core | `core/duo.py` | Regra de dupla de DPS por tank inimigo: classes, regras e trio → termos da coluna DUO e da ameaça (puro) |
| core | `core/team_format.py` | Composição do 5v5 e do 6v6: role de cada slot e slot do próprio jogador (puro) |
| core | `core/heroes.py` | Heróis/mapas embutidos + normalização + `build_matrix_dict` |
| core | `core/resolution.py` | Escala/interpolação, banco de templates, região do mapa |
| core | `core/models.py` | Dataclasses de domínio; `Hero.from_name` normaliza na fronteira |
| infra | `infra/capture.py` | Screen capture via MSS + recorte em memória |
| infra | `infra/format_detect.py` | Detecção automática do formato (5v5/6v6) e da borda da tabela na captura |
| infra | `infra/matching.py` | Template matching (OpenCV/NumPy/Pillow) |
| infra | `infra/map_detect.py` | OCR + fuzzy match do mapa (`token_set_ratio` + aliases por idioma) |
| infra | `infra/player_hero.py` | Detecção automática do herói/role do jogador (OCR do nome na scoreboard; reusa o OCR do `map_detect`) |
| infra | `infra/ocr_backends.py` | Backends de OCR plugáveis (Tesseract padrão; Windows.Media.Ocr opcional) |
| infra | `infra/perf.py` | Consumo de recursos: prioridade do processo, threads/OpenCL do OpenCV, instrumentação de tempo/memória (só `--debug`) |
| infra | `infra/datasource.py` | Leitura/cache das matrizes CSV, stats (com override do usuário) e layout |
| infra | `infra/validation.py` | Validação de matrizes/stats/templates na carga (aviso claro do que falta) |
| infra | `infra/stats_update.py` | Atualização das stats de meta pelo app (baixa o CSV publicado; sem deps externas) |
| infra | `infra/storage.py` | Persistência dos arquivos do usuário |
| infra | `infra/updater.py` | Auto-update via GitHub |
| tool | `tools/coletar_stats.py` | Scraper (owtics.gg, Playwright) que gera `stats_inputs.csv` (destino via argv) |
| tool | `tools/coletar_stats2.py` | Scraper alternativo/independente (site oficial da Blizzard, sem Playwright) → mesmo `stats_inputs.csv` |
| tool | `tools/coletar_stats3.py` | Coletor usado na publicação: Mestre + GM + todos os ranks + outras regiões + histórico (`data/stats_history/`) → `stats_bayes` → `stats_inputs.csv` |
| tool | `tools/stats_bayes.py` | Estimador bayesiano de winrate/pickrate por mapa em Mestre + GM (puro, numpy) |
| tool | `tools/xlsx_to_csv.py` | Converte as matrizes `.xlsx` (edição) em `.csv` (runtime) |
| tool | `tools/enemy_mult.py` | Diagnóstico de threat weight (consumidor do core) |
| tool | `tools/bump.py` | Sincroniza `version.txt` + `CHANGELOG` para um novo release |

### Relação entre os Módulos (pipeline TAB+1)

```
ui/console.main()
├── updater.check_for_updates()           → infra/updater.py
├── ui/roles.executar()                   → infra/storage.write_role()  [Roles.txt]
├── ui/favorites.executar()               → infra/storage.save_heroes_to_files()  [ALL/DPS/SUP/TANK.txt]
└── [TAB+1] → pipeline.run_pipeline()
    ├── capture.grab_screen()             → imagem completa (captura única)
    ├── player_hero.detect(full) → Hero?  → role AUTO-detectada (fallback: storage.read_role)
    ├── capture.crop_capture(full, role)  → CaptureResult (pula o slot do próprio jogador)
    ├── matching.match_bans() / match_lineup()   → BanList, Lineup (objetos Hero)
    ├── map_detect.detect(cap.full)       → MapDetection
    └── pipeline.rank(...)                → RankingResult
        ├── datasource.get_ally_matrix() / get_enemy_matrix() / read_stats_inputs() / load_duo_rules()
        └── core/scoring (+ core/duo): load_meta_strength + compute_threat_weights + rank_heroes
    → ui/ranking_view.render(result)      (única camada que imprime)
```

No modo `--debug`, `capture.save_debug_artifacts()` grava os PNGs de `print/`
e os fluxos CLI (`matching.executar()`, `map_detect.executar()`,
`pipeline.rank_from_files()`) mantêm os `.txt` em disco para uso standalone.

---

## Fluxo de Funcionamento

### Como o Sistema Inicia

1. O usuário executa `OWPick.exe` (pelo atalho criado pelo instalador) ou `python src\owpick\__main__.py` (dev)
2. `infra.resources.configure_windows_app_identity()` registra o AppUserModelID e o ícone da janela (identidade na taskbar do Windows)
3. `paths.ensure_dirs()` cria os diretórios de dados do usuário/cache e `paths.migrate_legacy_user_data()` migra `Roles.txt`/favoritos de versões antigas (que gravavam ao lado do exe); `settings.get()` carrega o `settings.json` validado e `setup_logging()` inicia o log — com `--debug` (ou `settings.debug`), a validação de dados (`validation.report_problems`) também roda. Logo depois do log, `storage.sync_role_files()` refaz os favoritos por role se algum herói favorito mudou de role (ver [`infra/storage.py`](#infrastoragepy))
4. `perf.tune_runtime()` aplica os ajustes de **consumo de recursos**: prioridade do processo abaixo do normal e OpenCV limitado a 1 thread sem OpenCL (ver [Consumo de recursos](#consumo-de-recursos-o-jogo-tem-prioridade))
5. `updater.cleanup_old_backup()` apaga o backup `OWPick.old` de um update
   anterior bem-sucedido; em seguida `updater.start_background_check()` verifica
   atualizações **em thread de fundo** (boot não bloqueia):
   - Baixa `version.json` do GitHub e compara com `version.txt` local
   - Se houver versão nova, avisa no console; o usuário aplica pelo comando
     `update` ou ao fechar o programa
6. Se `Roles.txt` não existir (em `%APPDATA%\OWPick`) → `roles.executar()` é chamado (escolha de role obrigatória)
7. Se `ALL.txt` não existir → `favorites.executar()` é chamado (configuração de favoritos)
8. A hotkey global de captura é registrada (padrão `TAB+1`, configurável na opção 5; combinações com TAB usam `keyboard.hook()` + `HotkeyDetector`, as demais `keyboard.add_hotkey`)
9. O loop de input de menu é iniciado em uma thread daemon separada
10. O programa entra em loop principal (`while True: time.sleep(1)`)

### Como os Dados Fluem entre os Módulos (pipeline em memória)

O pipeline acionado pela hotkey roda **inteiramente em memória** — nenhum PNG ou
`.txt` intermediário é escrito (só no modo `--debug` ou nos fluxos CLI
standalone):

```
[Jogo Overwatch aberto na tela de seleção]
        ↓
[hotkey de captura pressionada]  → ui/console._trigger_pipeline (thread)
        ↓
pipeline.run_pipeline(report, save_debug)
  - capture.grab_screen(): retângulo do cliente da janela do Overwatch (ctypes)
    ou monitor primário (fallback) — captura ÚNICA da tela
  - player_hero.detect(full) → role AUTO-detectada (herói do jogador via OCR do
    nome na scoreboard); se não identificar, storage.read_role() [fallback manual]
  - storage.read_playable_heroes(role)   [pré-requisito; %APPDATA%]
        ↓
pipeline.analyze(full_img, role)
  - crop_capture(full, role): interpreta data/layouts/ow_hero_select.json —
        detecta o formato (5v5: 10 slots; 6v6: 12) e recorta os slots × variações
        de perk (pula o slot da role) + 5 slots de ban,
        escalados por scale_and_clamp p/ a resolução atual (tudo em memória)
  - Em PARALELO (ThreadPoolExecutor, 2 workers):
      ├─ matching.match_bans(cap)   → BanList  (MAE direto vs assets/heroes/bans;
      │                                slot acima de BAN_MATCH_MAX_SCORE = vazio)
      │  matching.match_lineup(cap) → Lineup + MatchResult por slot
      │    - banco pelo TAMANHO do retrato (720p/2k); templates cacheados
      │    - cv2.matchTemplate TM_CCOEFF_NORMED (deslizamento vertical)
      │    - melhor variação de perk = menor score médio
      │    - slot acima de LINEUP_MATCH_MAX_SCORE → não identificado (excluído)
      └─ map_detect.detect(cap.full) → MapDetection
           - região do layout (get_scaled_map_region) → gray → autocontraste →
             2× → OCR (ocr_backends) → token_set_ratio vs nomes+aliases
           - score < MIN_CONFIDENCE → UNKNOWN (MetaStrength neutro)
        ↓
pipeline.rank(role, playable, allies, enemies, banned, mapa) → RankingResult
  - datasource.get_ally_matrix()/get_enemy_matrix()  [data/*.csv, cacheados]
  - datasource.read_stats_inputs()   [override do usuário > embutido]
  - datasource.load_duo_rules()      [data/dps_duo_rules.json, cacheado]
  - pesos: settings.weights_preset + custom_weights (resolve_weights)
  - core/scoring: load_meta_strength → compute_threat_weights → rank_heroes
      - a role do jogador decide a regra de dupla (coluna DUO e termo da ameaça)
      - exclui aliados já no time E banidos (regra rígida)
      - Recommendation.reasons acumula as contribuições (explicabilidade)
        ↓
ui/ranking_view.render(result)   [ÚNICA camada que imprime: tabela rich com
  cores por role, barras, painel de ameaças e, se ativado, o "por quê" do top-3]
```

No modo `--debug`, `capture.save_debug_artifacts()` grava os PNGs em
`%LOCALAPPDATA%\OWPick\cache\print\`, e os fluxos CLI standalone
(`matching.executar()`, `map_detect.executar()`, `pipeline.rank_from_files()`)
mantêm os `.txt` (`lineup.txt`, `bans.txt`, `current_map.txt`) — mesma
implementação de matching do fluxo em memória.

### Modelo de Scoring

```
S(h) = β_meta · m_scaled(h, k) + β_ctr · T_ctr(h) + T_syn(h) + DUO(h)

m_scaled(h, k) = α · clamp( conf · (wr(h) - wr̄_role(k)) / σ_role(k), -Mmax, +Mmax )  [MetaStrength]
conf           = pr / (pr + k0_role),   k0_role = pickrate neutra da role            [confiança da pickrate]
T_ctr(h)       = Σ_e w_e · C(h, e)                                                    [counter com threat weighting]
raw_e          = λ · Σ_a C(e,a) + μ · m(e,k) + ν · Σ_{e'≠e} Y(e,e') − λ · D(e)        [sinal bruto de ameaça; 0 = neutro]
w_e            = exp( A · tanh(raw_e / S) )                                           [multiplicador de ameaça; log-simétrico]
T_syn(h)       = Σ_a Y(h, a) · β_syn(h, a)                                            [sinergia; diagonal h==a ignorada]
β_syn(h, a)    = β_syn_sup_sup   se role(h) = role(a) = SUP   (só o Counter-first o define)
                 β_syn_mercy_dps se {h, a} = {Mercy, um DPS}  (1.0; todos os presets)
                 β_syn           nos demais pares
DUO(h)         = β_duo · ( dupla(h) + trio(h) )                                       [regra de dupla de DPS por tank inimigo]
```

> `DUO(h)` e `D(e)` (a dupla de DPS aliada já formada contra o tank inimigo)
> seguem as [Classes de DPS e regras por tank](#classes-de-dps-e-regras-por-tank-coluna-duo),
> que dependem da **role do jogador**.

> No `T_syn` da **Mercy** ainda entra a **regra do "DPS prioritário"**, que
> descarta aliados DPS da soma antes de aplicar os pesos acima — ver
> [DPS prioritário](#dps-prioritário-sinergia-mercy--dps).

O MetaStrength é o z-score da winrate **bruta por role** (DPS/TANK/SUP), atenuado
pela confiança da pickrate (`conf ∈ [0, 1]`), **sem shrinkage**. Cada herói é
comparado apenas com heróis da mesma função.

#### Multiplicador de Enemy Threat — `w_e = exp(A · tanh(raw_e / S))`

O peso de ameaça de cada inimigo transforma o **sinal bruto**
`raw_e = λ · Σ_a C(e,a) + μ · m(e,k) + ν · Σ_{e'≠e} Y(e,e') − λ · D(e)` em um
multiplicador aplicado ao counter term. São **quatro componentes** (0 = ameaça
neutra):

- `λ · Σ_a C(e,a)` — quão bem o inimigo countera o **seu** time;
- `μ · m(e,k)` — força do inimigo no mapa atual (MetaStrength);
- `ν · Σ_{e'≠e} Y(e,e')` — **sinergia do inimigo com o resto do time inimigo**
  (combo: um inimigo numa comp coesa é mais perigoso; anti-sinergia reduz a
  ameaça). Usa a **mesma matriz de sinergia `Y`** dos aliados, aplicada aos pares
  de inimigos, com a diagonal `e' == e` ignorada. **Exceção**: pares
  **Support × Support** contribuem **0** neste somatório (dois suportes juntos
  não elevam a ameaça). A exceção vale em **todos os presets** e **apenas** para
  a sinergia usada pelo Enemy Threat; o `T_syn` do ranking continua contando
  SUP × SUP normalmente. (Até a v1.2.16, DPS × DPS também era excluído; a
  exclusão saiu junto com os valores DPS × DPS da matriz.)
- `−λ · D(e)` — **dupla de DPS aliada já formada contra o tank inimigo** (v1.2.17):
  só jogando de **Suporte ou Tank**, com exatamente **2 DPS aliados** e `e` como
  **único tank inimigo**. `D(e)` é o valor da dupla na regra do tank (±2) mais o
  trio com a Zenyatta (+2), e usa o **mesmo λ** dos counters — a dupla é mais um
  counter entre o tank e o seu time. Ver
  [Classes de DPS e regras por tank](#classes-de-dps-e-regras-por-tank-coluna-duo).

#### Ajuste de Mercy "pocket" (aplicado sobre os `w_e` prontos)

Uma Mercy inimiga raramente é a ameaça em si: ela **concentra** a ameaça num DPS.
Como **etapa final** de `compute_threat_weights`, `apply_mercy_pocket` ajusta os
`w_e` já calculados (não entra no `raw` nem passa pela curva):

- Com **Mercy** no time inimigo e ao menos um de `Pharah, Sojourn, Ashe, Freja,
  Echo, Sierra, Emre, Cassidy, Soldier: 76`, o DPS de **maior prioridade
  presente** (nessa ordem) tem `w_e` × **1.5** e a Mercy `w_e` × **0.5**.
- Os demais heróis — **inclusive outros DPS da lista** — ficam × 1.
- **Exceção do Bastion**: Bastion junto de qualquer um de
  `{Sierra, Emre, Cassidy, Soldier: 76}` **cancela o ajuste inteiro** (todos × 1).
  A exceção tem **precedência absoluta** sobre a ordem de prioridade: Bastion +
  Emre cancela mesmo com uma Pharah presente. `Bastion + Pharah` **não** dispara a
  exceção (Pharah está fora desse subconjunto), então o ajuste normal se aplica.
- Vale em **todos os presets**.
- **Só do lado inimigo.** A regra do lado **aliado** que usa a mesma lista de 9
  DPS é outra — ver [DPS prioritário](#dps-prioritário-sinergia-mercy--dps).

A transformação é `w(raw) = exp( A · tanh(raw / S) )`, com as propriedades:

- `w(0) = 1` **exatamente** (`tanh(0) = 0`); `raw < 0 ⇒ w < 1`; `raw > 0 ⇒ w > 1`.
- **Contínua, suave (C∞) e estritamente monotônica** em `raw` — preserva a
  ordenação das ameaças.
- **Log-simétrica:** `w(−raw) = 1 / w(raw)` — down/upweight de mesma magnitude são
  recíprocos, o comportamento natural de um multiplicador.
- **Limitada** por `tanh ∈ (−1, 1)`: `w ∈ (e^{−A}, e^{+A})`, então **nunca fica
  não-positivo nem cresce sem limite**.

A curva é **ancorada em dois pontos escolhidos** (fonte única de verdade, em
`core/scoring.py`): passa **exatamente** por `w(−1.5) = 0.6` e `w(3.0) = 2.5`.
Como não há forma fechada para `A` e `S`, eles são derivados desses dois pontos
por bisseção no import (`_fit_log_symmetric`), resultando em `A ≈ 1.51` (⇒ teto
assintótico `e^A ≈ 4.5`) e `S ≈ 4.25`. Comportamento da curva:

| `raw` | −3 | −2 | −1.5 | −1 | −0.5 | 0 | 0.5 | 1 | 1.5 | 2 | 3 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `w` | 0.40 | 0.52 | **0.60** | 0.71 | 0.84 | **1.00** | 1.19 | 1.42 | 1.67 | 1.94 | **2.50** |

As âncoras ficam **dentro da faixa real** de `raw` (com as matrizes reais:
`Σ_a C(e,a)` tem `std ≈ 2.31` e `m(e,k)` `std ≈ 0.88`; `raw = λ·ΣC + μ·m` opera em
`~[−2, +2]`), então o multiplicador **responde de fato ao preset**: na faixa
típica `w` varia em `~[0.6, 1.7]`, e mudanças de `λ`/`μ` entre presets movem
visivelmente o peso e a ordenação das ameaças.

> Substitui o `softplus(1 + …)` das versões anteriores, que dava `w ≈ 1.313` em
> `raw = 0` e **não tinha teto** (podia explodir). O antigo piso `W_min` deixou de
> existir: o intervalo é estrutural (`tanh` limitado). A forma `exp(A·tanh(raw/S))`
> foi introduzida na v1.2.2; a **v1.2.3** ancorou em dois pontos. A calibração
> anterior usava âncoras `(−6, 0.5)`/`(8, 2.5)` que ficavam a ~10σ da faixa real
> de `raw`, deixando a curva quase reta (`w ∈ ~[0.97, 1.05]`) e insensível ao
> preset — por isso a **recalibração** para `(−1.5, 0.6)`/`(3.0, 2.5)`, que traz
> as âncoras para a faixa operacional e faz o Enemy Threat obedecer o preset.

**Parâmetros**:

| Parâmetro | Valor | Descrição |
|---|---|---|
| `ε` | 0.001 | Piso numérico da pickrate (não é proxy de amostra) |
| `Mmax` | 3.0 | Clamp do z-score do MetaStrength |
| `α` | 2.25 | Escala final do MetaStrength (multiplica `conf·z` já clampado) |
| `k0_role` | pickrate neutra | Pseudo-contagem da confiança: `conf = pr/(pr+k0_role)` |
| `λ` | 0.25 | Intensidade do threat weighting (componente counter) |
| `μ` | 0.3 | Intensidade do threat weighting (componente mapa) |
| `ν` | 0.10 | Intensidade do threat weighting (sinergia do inimigo com o time inimigo) |
| `THREAT_ANCHOR_LOW` | `(−1.5, 0.6)` | Ponto-âncora negativo do multiplicador de ameaça `(raw, w)` |
| `THREAT_ANCHOR_HIGH` | `(3.0, 2.5)` | Ponto-âncora positivo do multiplicador de ameaça `(raw, w)` |
| `A` (`THREAT_LOG_CAP`) | ≈ 1.51 | ln do teto assintótico — **derivado** dos dois âncoras |
| `S` (`THREAT_SCALE`) | ≈ 4.25 | Escala do `raw` — **derivada** dos dois âncoras |
| `β_meta` | 1.5 | Peso do MetaStrength no score total (preset "equilibrado") |
| `β_ctr` | 1.0 | Peso do counter term no score total |
| `β_syn` | 0.65 | Peso da sinergia no score total |
| `β_duo` | 1.0 | Peso da coluna DUO (regra de dupla de DPS por tank inimigo) |

Os valores acima são o preset **"equilibrado"** (default). `core/scoring.py`
expõe `ModelWeights` + `PRESETS`; o preset ativo vem de `settings.json`
(`weights_preset`), com overrides individuais via `custom_weights` (modo
avançado). Os presets reponderam os termos do score **e também o Enemy Threat**
(via `λ`, `μ` e `ν`), mantendo comuns apenas `α` e as âncoras estruturais da
curva de ameaça:

| Preset | `β_meta` | `λ` | `μ` | `ν` | `β_ctr` | `β_syn` | `β_duo` | Prioriza |
|---|---|---|---|---|---|---|---|---|
| **Equilibrado** (padrão) | 1.5 | 0.25 | 0.30 | 0.10 | 1.0 | 0.65 (1 em Mercy×DPS) | 1.0 | balanceia meta, counter e sinergia |
| **Counter-first** | 0.75 | 0.32 | 0.23 | 0.10 | 1.00 | 0.325 (0.65 em SUP×SUP; 1 em Mercy×DPS) | 1.0 | counterar o time inimigo (ameaça por counters) |
| **Meta-first** | 3.0 | 0.20 | 0.70 | 0.15 | 1.0 | 0.65 (1 em Mercy×DPS) | 1.0 | desempenho + comp coesa no mapa (ameaça por mapa e sinergia) |
| **Conforto+** | 1.5 | 0.18 | 0.20 | 0.06 | 1.0 | 1.25 (1 em Mercy×DPS) | 1.0 | sinergia com o seu time (ameaça de-enfatizada) |

O termo de dupla da ameaça (`−λ·D(e)`) usa o `λ` de cada preset. Por isso ele
também muda com o preset, e `β_duo` pesa só a coluna DUO.

> **Exceção de sinergia do Counter-first (SUP × SUP)**: no preset Counter-first,
> pares **Support × Support** utilizam um peso de sinergia de **0.65**, enquanto
> todas as demais combinações continuam utilizando **0.325**. Ou seja, com
> `Y(Ana, Cassidy) = 1` a contribuição é `1 × 0.325 = 0.325`, mas com
> `Y(Ana, Mercy) = 1` é `1 × 0.65 = 0.65`. A regra vale **somente** para o
> Counter-first e apenas quando **ambos** os heróis do par são da role SUP; é
> implementada pelo campo opcional `ModelWeights.beta_syn_sup_sup` (`None` nos
> demais presets ⇒ usa `beta_syn` para todos os pares).
>
> **Exceção de sinergia Mercy × DPS (v1.2.13)**: quando um dos heróis do par é a
> **Mercy** e o outro é **DPS**, a contribuição usa um peso **fixo de 1**
> (`ModelWeights.beta_syn_mercy_dps`) no lugar do `β_syn` do preset. Vale nos
> **quatro** presets — nenhum a desliga. Exemplo: `Y(Mercy, Cassidy) = 1`
> contribui `1 × 1 = 1` (e não `1 × 0.65` no Equilibrado). O peso é do **par**,
> então vale nas duas direções (Mercy candidata com DPS aliado, ou DPS candidato
> com Mercy aliada). **Mercy × Tank** e **Mercy × Suporte** continuam com os pesos
> normais do preset — inclusive a exceção SUP × SUP do Counter-first.
>
> **Precedência entre as duas exceções**: `SUP × SUP → beta_syn_sup_sup` (se
> definido) → `Mercy × DPS → beta_syn_mercy_dps` → `β_syn`. A primeira exige que
> os dois heróis tenham a **mesma** role e a segunda exige roles **distintas**
> (Mercy é SUP, o outro lado é DPS), então elas nunca competem pelo mesmo par.
>
> **Saiu na v1.2.17 — exceção DPS × DPS**: desde a v1.2.12 os pares DPS × DPS
> usavam um peso fixo de 0.65 (`beta_syn_dps_dps`, menos no Conforto+). O campo
> saiu junto com os valores DPS × DPS da matriz, que deram lugar à
> [regra de dupla por tank](#classes-de-dps-e-regras-por-tank-coluna-duo). Um
> `custom_weights` antigo com `beta_syn_dps_dps` passa a ser inválido; como a
> validação é tudo-ou-nada, **todos** os overrides daquele settings são
> descartados, com aviso.

O componente `ν` mede a **sinergia do inimigo com o próprio time inimigo** (combo):
"Meta-first" o valoriza mais (comp coesa é ameaça), "Conforto+" o de-enfatiza junto
com os demais eixos de ameaça. Como `λ`/`μ`/`ν` agora diferem por preset, **trocar o
preset muda o multiplicador de ameaça, o ranking de ameaças, o counter score e o
ranking final** — não só os pesos do score. As colunas da tabela de ranking (`MAP META`, `COUNTER`,
`SYNERGY`, `DUO`) são as **contribuições já ponderadas** (por `β_meta`/`β_ctr`/`β_syn`/`β_duo`)
que entram no `TOTAL`, de modo que vale **`TOTAL = MAP META + COUNTER + SYNERGY + DUO`**
exatamente — o usuário confere a soma olhando a tabela.

Heróis já presentes no time aliado **e heróis banidos no competitivo** são
**excluídos do ranking** (regra rígida — mesmo tratamento de indisponibilidade).

### Build e Distribuição

O build completo é feito pelo **`packaging/build.bat`**, que executa três etapas em sequência (a versão é lida de `version.txt`, fonte única):

1. **PyInstaller** (`packaging/overwatch.spec`) → `dist/OWPick/` (one-folder). O spec espelha no bundle:
   - Todos os módulos Python do pacote `owpick`
   - `assets/` — templates de heróis (`heroes/720p|2k|bans`), Tesseract OCR (`ocr/`), strings de UI (`i18n/`) e o ícone
   - `data/` — as matrizes **CSV** (`synergies.csv`, `counters.csv`), as regras de dupla de DPS (`dps_duo_rules.json`), o layout de captura (`layouts/ow_hero_select.json`) e `stats_inputs.csv` (o histórico `data/stats_history/` fica de fora: é insumo da publicação, não do app)
   - `version.txt`
   - Os `.xlsx` de edição e as ferramentas de `tools/` **não** são empacotados
2. **Zip do auto-updater** → `dist/OWPick_v<versão>.zip` (a pasta `dist/OWPick/` inteira; formato consumido pelo `updater.py`)
3. **Inno Setup** (`packaging/installer.iss`) → `dist/OWPick Installer.exe`

Quando `OWPick.exe` é executado, o PyInstaller resolve os assets em `sys._MEIPASS`. A função `infra.resources.resource_path()` resolve os caminhos corretos tanto no modo desenvolvimento (relativos à raiz do repositório, independente do CWD) quanto no executável.

**Distribuição (GitHub Releases)** — cada release publica dois artefatos:

| Artefato | Público | Papel |
|---|---|---|
| `OWPick Installer.exe` | Novos usuários | Instalação com atalhos e desinstalador; esconde a pasta `_internal` |
| `OWPick_v<versão>.zip` | Auto-updater | Baixado e aplicado automaticamente pelo `updater.py` (URL em `version.json`) |

**Requisito de build**: Inno Setup 6 instalado (o `build.bat` procura em `%LOCALAPPDATA%\Programs\Inno Setup 6` e `%ProgramFiles(x86)%\Inno Setup 6`). Não é dependência Python — não pertence ao `requirements.txt`.

**Release automatizado por tag** (`.github/workflows/release.yml`, tarefa 7.3):
um push de tag `v*` dispara, no runner Windows, o `build.bat` completo, gera os
`sha256`, cria a GitHub Release com o `.zip` + instalador e **commita o
`version.json`** atualizado na `main` (só então os usuários veem a atualização).
O script local `tools/bump.py X.Y.Z` sincroniza `version.txt` e o `CHANGELOG`
antes de criar a tag (o workflow valida que a tag bate com o `version.txt`).

### Instalador (`installer.iss`)

O instalador é per-user e **deliberadamente não requer administrador**:

- **Diretório de instalação**: `%LOCALAPPDATA%\Programs\OWPick` (`PrivilegesRequired=lowest`). Essencial para o auto-updater: o `robocopy` do update sobrescreve a instalação, o que exige permissão de escrita — instalar em `Program Files` quebraria o update.
- **Atalhos** (Menu Iniciar + Área de Trabalho opcional) gravados com `AppUserModelID: "DaviGiuberti.OWPick"` — o mesmo AUMID declarado em runtime (ver abaixo). É o vínculo oficial pelo qual a taskbar resolve o ícone do app.
- **Versão**: lida de `version.txt` em tempo de compilação (`#define` do preprocessador) — nenhuma duplicação de versão no script.
- **AppId fixo** (GUID): novas versões do instalador atualizam a mesma instalação em vez de criar outra.
- **Aviso de Termos de Serviço** (tarefa 8.1): antes de instalar, um diálogo de confirmação (`InitializeSetup`) informa que o OWPick é um observador passivo (sem overlay, sem leitura de memória, sem automação de input), mas que ferramentas externas são área cinzenta do ToS — o uso é por conta do usuário.
- **Desinstalador**: registrado em "Aplicativos instalados" do Windows; remove também arquivos residuais de versões antigas gravados ao lado do exe (`Roles.txt`, favoritos, `print/` etc.). Os dados atuais do usuário vivem em `%APPDATA%\OWPick` e **não** são removidos pelo update.
- Idiomas: PT-BR e EN; ícone do instalador: `icone.ico` do projeto.

### Ícone na barra de tarefas (Windows 10/11)

**Problema**: com `console=True`, no Windows 11 o host de console padrão é o **Windows Terminal** — a janela pertence ao Terminal, e a taskbar agrupa janelas por **AppUserModelID (AUMID)**; sem AUMID explícito, o OWPick herdava a identidade do Terminal e exibia o ícone genérico de terminal (no Windows 10 o host `conhost` herda o ícone do exe, por isso funcionava).

**Solução em três partes** (todas necessárias):

1. `infra.resources.configure_windows_app_identity()` — chamada no início de
   `ui.console.main()`: declara o AUMID `DaviGiuberti.OWPick`
   (`SetCurrentProcessExplicitAppUserModelID`) e aplica o ícone embutido do exe
   à janela do console (`WM_SETICON`).
2. Atalhos do instalador com o **mesmo AUMID** — a taskbar resolve o ícone de
   um AUMID a partir do atalho do Menu Iniciar correspondente.
3. `icone.ico` multi-tamanho (16/20/24/32/40/48/64/128/256 px) — a taskbar usa
   os tamanhos pequenos; o arquivo original só tinha 256×256.

### Auto-update

O sistema de auto-update (`infra/updater.py`) detecta a nova versão via
`version.json` no GitHub e aplica o `.zip` com um `.bat` gerado dinamicamente
(usando `robocopy`) sobre o diretório de instalação — compatível com a
instalação per-user do instalador.

**Checagem não bloqueante no boot** (tarefa 7.2): a verificação roda em uma
thread daemon (`updater.start_background_check`) — o boot é imediato, sem
`input()` nem I/O de rede travando a inicialização. Havendo versão nova, o
resultado é publicado em `updater.pending_update` e a UI avisa com uma linha no
console. O usuário aplica pelo comando `update` **ou** ao encerrar o programa
(`updater.apply_pending_update`). O fluxo bloqueante clássico
(`check_for_updates`, com `ask` injetável) permanece para uso via CLI/testes.

**Update seguro com rollback** (tarefa 7.1): o `.bat` gerado
(`updater._build_update_bat`) aplica a atualização nesta ordem:

1. Renomeia a instalação atual (`OWPick.exe` + `_internal/`) para `OWPick.old/`
   — `move` no mesmo volume é um rename atômico, então a versão antiga fica
   íntegra.
2. Copia a nova versão com `robocopy`.
3. Se o `robocopy` falhar (`ERRORLEVEL >= 8`), **restaura** o `OWPick.old` e
   **relança a versão antiga** — o usuário nunca fica sem app.
4. Em caso de sucesso, relança o `OWPick.exe`. O app novo, ao subir, apaga o
   `OWPick.old` (`updater.cleanup_old_backup`, chamado no início de
   `console.main`) — confirmando que a atualização deu certo.

---

## Detalhamento dos Módulos (`src/owpick`)

> Os antigos módulos flat (`main.py`, `screenshot.py`, `comparar.py`, `map.py`,
> `choose_ow_hero.py`, `utils.py`, `favoriteHero.py`) foram reorganizados nas
> três camadas abaixo durante a v1.2.0. Esta seção descreve o estado atual.

---

### Camada de aplicação (cross-cutting)

#### `__main__.py`

Ponto de entrada (`python -m owpick` e entry do PyInstaller): garante `src/` no
`sys.path` e chama `ui.console.main()`.

#### `pipeline.py` — casos de uso

| Função | Descrição |
|---|---|
| `RankingResult` | Dataclass com o resultado completo (role, lineup, bans, mapa, ameaças, recomendações, excluídos) — a `ui` só formata |
| `analyze(full_img, role, report, save_debug)` | `crop_capture(full_img, role)` → matching → OCR, tudo **em memória**; matching de bans+lineup roda **em paralelo** ao OCR do mapa (`ThreadPoolExecutor(max_workers=2)` — o Tesseract é subprocess-bound e o OpenCV libera o GIL); reporta slots não identificados. `full_img`/`role` são injetados pelo `run_pipeline` (que já capturou e resolveu a role); ausentes ⇒ captura e lê a role manual (compat. CLI/testes) |
| `rank(role, playable, allies, enemies, banned, mapa)` | Matrizes via `datasource`, pesos do preset ativo (`settings` + `resolve_weights`), `load_meta_strength` + `compute_threat_weights` + `rank_heroes` → `RankingResult` |
| `_resolve_role(full_img, report)` | Role efetiva: `player_hero.detect(full_img)` (detecção automática do herói do jogador) e usa a role dele; se não identificar, cai para `storage.read_role()` (role manual) |
| `run_pipeline(report, save_debug)` | Caso de uso completo da hotkey de captura: captura a tela UMA vez (`grab_screen`), resolve a role (`_resolve_role`), lê favoritos e chama `analyze` + `rank`; `None` se role/favoritos ausentes (mensagens "o que houve + o que fazer") |
| `rank_from_files()` | Fluxo standalone por arquivos (equivalente ao antigo `choose_ow_hero`): lê `lineup.txt`/`bans.txt`/`current_map.txt` do cache e ranqueia |

O parâmetro `report` é um callback de progresso (a UI passa o console rich);
`save_debug=True` grava os PNGs intermediários (modo `--debug`). No modo debug,
cada etapa (`captura`, `ocr-role`, `recorte`, `matching`, `ocr-mapa`, `ranking`)
é cronometrada por `perf.stage` e vai para o `owpick.log`.

#### `paths.py`

Separa os **três tipos de dado** (nenhum módulo usa caminho relativo/CWD):

| Função | Local | Conteúdo |
|---|---|---|
| `user_data_dir()` | `%APPDATA%\OWPick` | settings.json, Roles.txt, favoritos, stats override, logs |
| `cache_dir()` | `%LOCALAPPDATA%\OWPick\cache` | `print/` (debug), lineup/bans/current_map.txt (fluxo CLI) |
| `logs_dir()` | `%APPDATA%\OWPick\logs` | log rotativo |

`user_file`/`cache_file`/`ensure_dirs` são os helpers; `migrate_legacy_user_data()`
copia `Roles.txt`/favoritos do diretório do exe/CWD (versões antigas) para o novo
local **sem nunca sobrescrever** dados já migrados.

#### `settings.py`

Settings único, **tipado e validado** (`settings.json` em `%APPDATA%\OWPick`).
Campo inválido cai para o default com aviso claro e **nunca derruba o boot**;
chaves desconhecidas são ignoradas com aviso; campo `version` para upgrades de
esquema. API: `get()` (cacheado) / `save()` / `reload()` / `parse()`.

| Campo | Descrição |
|---|---|
| `hotkey` | Combinação de captura (default `["tab", "1"]`) |
| `language` | Idioma da UI: `pt-BR` (default) ou `en` |
| `debug` | Equivale à flag `--debug` |
| `explain_ranking` | Liga/desliga o "por quê" dos top-3 |
| `weights_preset` / `custom_weights` | Preset de pesos do modelo + overrides individuais |
| `low_priority` | `true` (default) roda o processo em `BELOW_NORMAL_PRIORITY_CLASS` — o jogo ganha a CPU na disputa (ver [Consumo de recursos](#consumo-de-recursos-o-jogo-tem-prioridade)) |
| `opencv_threads` | Threads internas do OpenCV. `None` = default do OWPick (1); `0` = deixa o OpenCV decidir |
| `scraper_region` / `scraper_tier` | Passados ao scraper na atualização de stats |
| `lineup_match_max_score`, `ban_match_max_score`, `map_min_confidence`, `updater_url` | Overrides avançados; `None` = default calibrado do módulo dono |
| `profiles` / `active_profile` | Múltiplos perfis (role + favoritos + preset + tier) |

#### `i18n.py`

`t(chave, **placeholders)` lê `assets/i18n/pt-BR.json` e `en.json`; o idioma vem
de `settings.language`. Degradação segura em cadeia (idioma → pt-BR → a própria
chave); placeholder inválido devolve o texto cru — uma string nunca derruba o app.

#### `log.py`

`setup_logging(debug)`: `RotatingFileHandler` (2×1MB) em `%APPDATA%\OWPick\logs`
no nível DEBUG + console em INFO. `--debug` (ou `settings.debug`) sobe o console
para DEBUG, preserva os PNGs intermediários e liga a **instrumentação de tempo
por etapa** do pipeline (`infra/perf.stage`; ver
[Consumo de recursos](#instrumentação---debug)). `DEBUG_MODE` é lido **do
módulo** pelos consumidores (nunca importado por valor): `setup_logging` só o
define depois que os demais módulos já foram importados.

---

### `core/` — domínio puro (ZERO I/O)

Os dados (DataFrames, matrizes, layout) chegam ao core **por parâmetro** — nunca
lidos dentro dele. `core` não importa `infra` nem `ui`.

#### `core/heroes.py`

Fonte de verdade dos dados embutidos e da normalização:

- `HEROES_ROLES` (24 DPS, 15 TANK, 16 SUP), `MAPS_DATA` (31 mapas), `SLOTS`, `VALID_ROLES`
- `MAP_ALIASES` + `get_map_search_index()`: aliases por idioma (ex.: `"Rota 66"`)
  mapeados de volta ao nome **canônico** (chave do `stats_inputs.csv`) — só entram
  aliases ancorados em token distintivo (evita falso positivo com OCR ruidoso)
- `normalize_hero_name(name)`: NFKD → remove acentos → minúsculas → não-alfanuméricos
  viram `-` (`"D.Va"`→`"dva"`, `"Soldier: 76"`→`"soldier-76"`, `"Lúcio"`→`"lucio"`)
- `build_matrix_dict(df)`: DataFrame → `dict[herói_norm][col_norm] = valor` (NaN descartado)
- `get_role_neutral_pickrates()`: pickrate neutra por role (usada pelo MetaStrength)

#### `core/resolution.py`

Matemática de resolução e recorte (pura):

| Função | Descrição |
|---|---|
| `resolution_scale(full_w)` | Fator linear em relação à base 1280×720 |
| `nearest_resolution_key(w, h)` | Âncora mais próxima (`"720p"`/`"2k"`); empate → maior |
| `pick_template_bank(portrait_px)` | Banco cujo retrato representativo é o mais próximo em **tamanho**; empate → 2k |
| `template_bank_for_resolution(full_w)` | Escala o retrato-base pela resolução e delega acima |
| `scale_and_clamp(...)` | Função **canônica** de conversão de caixa base → resolução atual (com clamp) |
| `get_scaled_map_region(w, h, config)` | Região do mapa para qualquer resolução: âncora exata, interpolação (1080p) ou extrapolação proporcional |

**Escolha do banco de templates por tamanho de retrato** — em vez da resolução
da tela, decide pelo tamanho do retrato que será comparado
(`TEMPLATE_BANK_PORTRAIT_PX = {"720p": 41, "2k": 82}`, `BASE_PORTRAIT_PX = 41`);
o limiar entre bancos é o ponto médio (≈61,5px), regra genérica sem `if` por
resolução:

| Resolução | Retrato do lineup | Banco (lineup) |
|---|---|---|
| 720p  | ~41px   | 720p |
| 1080p | ~61,5px | **2k** |
| 2K    | ~82px   | 2k |

Os **bans não passam por esta escolha** — usam o banco dedicado
`assets/heroes/bans/` (fonte 128px, redimensionada para `BAN_COMPARE_SIZE` em
qualquer resolução).

#### `core/models.py`

Dataclasses de domínio — a normalização acontece **uma vez, na fronteira**:

| Tipo | Papel |
|---|---|
| `Hero` | `from_name()` normaliza e resolve a role; erros aliado/inimigo viram erros de tipo |
| `MatchResult` | `(hero, score, confident)` — resultado de um slot |
| `Lineup` / `BanList` | Times identificados / heróis banidos |
| `MapDetection` | `(name, score)`; `UNKNOWN` quando não identificado |
| `CaptureResult` | Captura em memória: `full` + recortes por perk + recortes de ban |
| `Recommendation` | `(hero, meta, counter, synergy, total, duo, reasons)`. `total = meta + counter + synergy + duo`; `reasons` alimenta a explicabilidade |

#### `core/scoring.py`

MetaStrength + threat weighting + ranking (ver [Modelo de Scoring](#modelo-de-scoring)):

| Item | Descrição |
|---|---|
| Constantes | `EPS`, `MMAX`, `ALPHA`, `LAMBDA`, `MU_THREAT`, `THREAT_ANCHOR_LOW/HIGH`, `THREAT_LOG_CAP`/`THREAT_SCALE` (derivados), `BETA_META/CTR/SYN`, `BETA_DUO` (1.0), `BETA_SYN_MERCY_DPS` (1.0), `NEUTRAL_WEIGHT` (= 1.0), `THREAT_SYNERGY_EXCLUDED_ROLES` (`{"SUP"}`), `MERCY_POCKET_*`, `MERCY_SYNERGY_PRIORITY_DPS` |
| `threat_multiplier(raw, log_cap, scale)` | Multiplicador de ameaça `exp(A·tanh(raw/S))`; `w(0)=1`, log-simétrico, ancorado em `w(−1.5)=0.6` e `w(3.0)=2.5` |
| `_fit_log_symmetric(anchor_lo, anchor_hi)` | Deriva `(A, S)` por bisseção para a curva passar pelos dois pontos-âncora |
| `ModelWeights` + `PRESETS` + `resolve_weights` | Presets nomeados ("equilibrado" = default, "counter-first", "meta-first", "conforto+") + overrides do modo avançado |
| `load_meta_strength(stats_df, mapa, alpha)` | z-score da winrate bruta **por role**, atenuado pela confiança da pickrate |
| `compute_threat_weights(..., role, duo_rules)` | `w_e = threat_multiplier(λ·Σ C(e,a) + μ·m(e,k) + ν·Σ Y(e,e') − λ·D(e))` (counters + mapa + sinergia do time inimigo + dupla de DPS aliada contra o tank, via `core.duo.duo_threat_value`; 0 = neutro). Pares **SUP × SUP** são ignorados no termo de sinergia, em todos os presets (só aqui, não no `T_syn` do ranking). Sem `duo_rules`, o termo de dupla some. Encerra chamando `apply_mercy_pocket` |
| `apply_mercy_pocket(w, enemies)` | Etapa final do threat weighting: Mercy + DPS "pocketável" ⇒ ×1.5 no DPS de maior prioridade e ×0.5 na Mercy; Bastion + `{Sierra, Emre, Cassidy, Soldier: 76}` cancela o ajuste |
| `_pair_beta_syn(weights, role_a, role_b, key_a, key_b)` | β_syn do par: `beta_syn_sup_sup` (SUP×SUP) → `beta_syn_mercy_dps` (Mercy×DPS) → `beta_syn` |
| `_mercy_dps_synergy_filter(ally_row, ally_keys)` | Regra do "DPS prioritário": chaves dos DPS aliados **descartados** do `T_syn` da Mercy (sobra só o prioritário de maior `Y(Mercy, ·)`). O(nº de aliados), aplicada só quando a candidata é a Mercy |
| `calculate_hero_score(..., role, duo_rules)` | Componentes meta/ctr/syn/duo **já ponderados por β** (⇒ `total = meta + ctr + syn + duo`) + **acumula contribuições por origem em `reasons`** (counters, sinergias, dupla, mapa); o β de cada par de sinergia sai de `_pair_beta_syn`, os DPS descartados por `_mercy_dps_synergy_filter` não somam nem geram razão, e a coluna DUO é `β_duo · Σ core.duo.duo_terms(...)` (0 sem `duo_rules`) |
| `rank_heroes(..., role, duo_rules)` | Exclui aliados + banidos e devolve `Recommendation`s ordenadas |

#### `core/duo.py`

Regra de dupla de DPS por tank inimigo (v1.2.17; ver
[Classes de DPS e regras por tank](#classes-de-dps-e-regras-por-tank-coluna-duo)).
Puro: recebe as regras já lidas por parâmetro.

| Item | Descrição |
|---|---|
| `DuoRules` / `TankRule` / `Trio` | Classes por eixo (`{eixo: {chave do herói: classe}}`), Flanker, regras por tank (valor de cada par de classes) e trios, com chaves de herói normalizadas. `EMPTY_DUO_RULES` = tudo neutro |
| `parse_duo_rules(data)` | JSON de `data/dps_duo_rules.json` → `DuoRules`. Só estrutura (chave ausente ou par mal escrito levanta erro); a consistência é do `infra/validation` |
| `class_pair` / `parse_class_pair` | Par de classes **sem ordem** (`"Hitscan+Flex"` = `"Flex+Hitscan"`) |
| `duo_terms(candidate, allies, enemies, role, rules)` | `[(valor, rótulo)]` da coluna DUO: a dupla (jogando de DPS) e o trio (DPS ou Zen candidata). Lista vazia fora das condições da regra |
| `duo_threat_value(enemy, allies, enemies, role, rules)` | `D(e)` da ameaça: a dupla aliada já formada contra o único tank inimigo (jogando de SUP/TANK), + trio |

#### `core/ports.py`

`Protocol`s das fronteiras: `ScreenCapturer`, `MetaSource`, `MatrixSource`.

---

### `infra/` — I/O (captura, matching, OCR, dados, persistência, update)

#### `infra/capture.py`

| Função | Descrição |
|---|---|
| `find_overwatch_client_rect()` | Localiza a janela do Overwatch via `ctypes`/user32 (`FindWindowW` + `GetClientRect`/`ClientToScreen`); `None` se ausente/minimizada |
| `grab_screen()` | Captura o retângulo do cliente do jogo (multi-monitor/modo janela) ou **cai para o monitor primário**; avisa se o aspecto não for ~16:9 |
| `crop_capture(img, role)` | **Interpreta o layout versionado** (`data/layouts/ow_hero_select.json`): detecta o formato e recorta os slots dele (10 no 5v5, 12 no 6v6) × variações de perk (4; no 6v6, mais a `medido`), com `vertical_buffer` e sem o slot da role do jogador, + 5 slots de ban (recorte exato, sem buffer) — tudo **em memória** |
| `capture()` | `grab_screen` + `crop_capture` → `CaptureResult` |
| `save_debug_artifacts(cap)` | Grava os PNGs em `cache/print/` (apenas `--debug` ou fluxo CLI) |

#### `infra/format_detect.py`

Decide se a captura é **5v5 ou 6v6** (`detect(full_img) -> TeamFormat`), sem
configuração do usuário. No 6v6 a scoreboard tem outra geometria (base 720p):

| | 5v5 | 6v6 |
|---|---|---|
| Ordem dos slots | 1 tank, 2 DPS, 2 suportes | 2 tanks, 2 DPS, 2 suportes |
| Passo entre linhas / retrato | 44 px | 37,5 px (× 0,852) |
| Topo do primeiro aliado / inimigo | 125 / 396 | 122,5 / 391 |
| Retrato sem perk (borda esquerda) | 230 | 268 |
| Slot do jogador (TANK / DPS / SUP) | ally1 / ally2 / ally4 | ally1 / ally3 / ally5 |
| Região do nome do herói do jogador | 789, 238, 130×39 | 749, 242, 130×32 |

Os bans e o nome do mapa ficam no mesmo lugar nos dois.

**Como decide**: compara a cor mediana de três faixas horizontais (seção
`format_detection` do layout): o *vão* entre os times (384–388), a *linha* inimiga
(398–401) e a *sonda* (392,5–394,5), que já é tabela no 6v6 e ainda é vão no 5v5. Se
a sonda se parece com a linha, é 6v6. A comparação é da captura contra ela mesma,
então não depende das cores de time (daltonismo). Nas 9 capturas 5v5 e nos quadros
6v6 do replay, a sonda fica a 0–9 (soma das diferenças RGB) do lado certo e a
107–212 do outro. Sem contraste entre vão e linha (não é a scoreboard, ou o TAB ainda
está abrindo ou fechando), vale **5v5**.

`table_left` mede a borda esquerda da tabela no cabeçalho claro. A tabela é
centralizada e alarga quando aparecem colunas de perk, então os retratos andam para a
esquerda. No 5v5 as quatro posições foram medidas em captura. No 6v6 só a posição sem
perk foi medida; as outras três são as do 5v5 × 0,852. Por isso o 6v6 tem uma
**quinta variação** (`medido`), com a borda lida na própria captura.

> **O que ainda não tem captura real**: retratos inimigos revelados e a tabela com
> perks no 6v6. O replay de calibração (18/12/2026) é de antes de a partida começar.
> `tests/test_team_format.py` cobre os dois casos com montagens. A **Fila Aberta 6v6**
> com outra composição (ex.: 3 DPS e 1 tank) também não é suportada: a role de cada
> slot é fixa em 2-2-2.

#### `infra/matching.py`

Template matching do lineup e dos bans, consumindo `CaptureResult`:

**Constantes**: `BASE_CROP_SIZE = (42, 57)` e `BASE_WINDOW_HEIGHT = 42` (720p,
escalados pela resolução); `LINEUP_MATCH_MAX_SCORE = 0.70` (limiar de confiança
do lineup, escala `1 − TM_CCOEFF_NORMED ∈ [0, 2]`); `BAN_COMPARE_SIZE = (48, 48)`,
`BAN_FRAME_FRACTION = 0.05`, `BAN_MATCH_MAX_SCORE = 0.12` (MAE normalizado).
Os dois limiares aceitam override via `settings.json`.

**Lineup** (`match_lineup(cap)`):
1. Banco escolhido pelo **tamanho do retrato** (`template_bank_for_resolution`)
2. Templates **cacheados** por `(banco, tamanho)` (`lru_cache(maxsize=1)` —
   resolução nova invalida sozinha; `maxsize=1` porque uma sessão usa um banco
   por vez, então alternar tela cheia/janela não deixa bancos antigos residentes)
3. `find_best_match_sliding`: `cv2.matchTemplate` com **`TM_CCOEFF_NORMED`**
   (correlação de média zero — imune a brilho/HDR/highlight); como o template tem
   a largura do recorte, o mapa de resultado é 1D = deslizamento vertical em C++
4. Melhor variação de perk = menor score médio
5. Slot com score acima do limiar → **não identificado** (`confident=False`),
   **excluído** do lineup (fora das somas de counter/sinergia) e reportado na saída

6. **Silhueta "?"** (herói ainda não revelado): o slot é comparado também com
   `assets/heroes/oculto/silhueta.png`; se ela casar melhor que qualquer herói, o slot
   sai como `hidden` e fica fora do lineup. Nenhum limiar resolveria: a silhueta marca
   0,35–0,45 contra Moira, Soldier: 76 e D.Mon, a mesma faixa de matches legítimos.
   Antes disso, um TAB+1 antes de a partida começar dava um time inimigo inteiro de
   heróis fantasmas, também no 5v5.

No 6v6 o retrato é menor: `cap.portrait_scale` (0,852) entra na escala dos templates e
na escolha do banco (em 1080p o 6v6 usa o banco 720p), e `cap.team_format` diz a role
de cada slot.

**Bans** (`match_bans(cap)`): matching **direto** (sem janela deslizante) contra o
banco dedicado `assets/heroes/bans/` (ícones 3D oficiais, 128px, pasta plana):
descarta a moldura vermelha da UI, redimensiona para `BAN_COMPARE_SIZE` e calcula
o MAE; melhor MAE acima do limiar = slot **vazio**. Validação em captura real 2K:
5/5 corretos (MAE 0.048–0.077; 2º colocado ≥ 0.17; sem ban ≥ 0.13).

`executar()` mantém o fluxo CLI standalone: lê `cache/print/`, escreve
`lineup.txt`/`bans.txt` — **mesma implementação de matching** do fluxo em memória.

#### `infra/map_detect.py`

`detect(full_img) → MapDetection`, em memória:

1. Região do nome do mapa via `get_scaled_map_region` + âncoras do layout
   (`datasource.load_capture_config`). A âncora **720p foi recalibrada na v1.2.0**
   (left 890→1055; agora consistente com a âncora 2K ÷ 2) — o OCR passou a ler o
   nome do mapa corretamente também em 720p
2. Pré-processamento: grayscale → autocontraste → upscale 2× (LANCZOS)
3. OCR via `ocr_backends.run_ocr` (Tesseract embutido por padrão, `--psm 7`)
4. `identify_map`: **uma** chamada a `rapidfuzz.process.extractOne` com
   `fuzz.token_set_ratio` (`processor=str.upper`) contra o índice canônico +
   aliases por idioma; devolve sempre o nome **canônico**
5. `MIN_CONFIDENCE = 30.0` (override no settings): abaixo disso → `UNKNOWN`
   (MetaStrength neutro, ranking continua)

> **Mapa que falta em `MAPS_DATA` não vira `UNKNOWN`.** Com o limiar em 30, um nome
> fora da lista costuma casar com um mapa parecido: antes da v1.2.19, `"AATLIS"`
> virava **Ilios** com score 54,5 (e `"ATLIS"`, 60), e o ranking usava o meta do
> Ilios. Por isso um mapa novo do jogo deve entrar em `MAPS_DATA` logo (o
> `coletar_stats3` avisa quando o filtro da Blizzard tem um mapa que o projeto não
> tem). Ao adicionar o Aatlis, nenhuma de 2.248 variantes ruidosas dos outros
> nomes e aliases passou a casar com ele.

`executar()` é o fluxo CLI (lê `cache/print/full.png`, grava `current_map.txt`).

`extract_text_from_image(full_img, region, preprocess=None, psm=DEFAULT_PSM)` é
**genérico** (recorta a região → pré-processa → OCR) e é **reutilizado** pelo
`player_hero` para ler o nome do herói do jogador — mesmo recorte e mesmo
backend, sem duplicação. O pré-processo padrão é `preprocess_for_ocr` (grayscale
→ autocontraste → upscale 2× LANCZOS), a função com que **todos** os limiares de
confiança foram calibrados; os dois parâmetros opcionais existem para que um
chamador possa **tentar outro pré-processo/psm** sem reimplementar o recorte (o
`player_hero` usa isso na v1.2.15 — ver a cascata de leituras abaixo). Os
defaults reproduzem o comportamento anterior byte a byte, e a detecção do **mapa**
continua usando só eles.

#### `infra/player_hero.py`

`detect(full_img) -> Hero | None`, em memória: identifica automaticamente o herói
(e a role) que o **jogador** está usando, para o pipeline do TAB+1 usar essa role
no lugar da manual.

1. `name_region(w, h)`: caixa do **nome do herói** na scoreboard (região versionada
   em `data/layouts/ow_hero_select.json → player_hero.name_region`, base 720p),
   escalada por `resolution.scale_and_clamp` — **mesmo mecanismo** dos demais
   recortes, compatível com 720p/1080p/2K/4K sem lógica por resolução
2. `read_hero_name`: OCR do recorte via `map_detect.extract_text_from_image`
   (reuso do recorte e do backend de OCR), percorrendo a cascata `_OCR_RECIPES`
   descrita abaixo
3. `identify_hero`: **uma** chamada a `rapidfuzz.process.extractOne` com
   `fuzz.token_set_ratio` contra `heroes.get_all_heroes()`, com um processor
   (`_strip_upper`) que deixa o match tolerante a caixa/acentos **e a pontuação**
   preservando os espaços (o ruído do OCR ao lado do nome — ex.: o badge de role —
   vira token separado e não contamina o nome). Devolve o nome **canônico**
4. `MIN_CONFIDENCE = 60.0` (score do fuzzy): nenhuma tentativa acima do seu limiar
   → `None` (o pipeline usa a role manual como **fallback**). A role sai de
   `Hero.from_name(nome).role` (`HEROES_ROLES`)

**Nomes de três letras: D.Va, Mei e Ana (v1.2.20)**. Neles cada letra errada custa um
terço do score, e o OCR falhava em parte das resoluções: a D.Va em 5 e a Mei em 2 das
combinações de captura × largura medidas, contra zero nos nomes maiores. É um **caso
especial** de propósito: como a scoreboard escreve o nome sempre na mesma fonte, tamanho
e cor, `match_short_name` compara a **imagem** do recorte com os modelos de
`assets/heroes/nomes/` (`TM_CCOEFF_NORMED`) **antes** do OCR. Se um casar, o OCR nem roda.

- **Limiar** `SHORT_NAME_MIN_SCORE = 0,87`. De 720p a 4K, o nome certo marca de 0,914
  para cima; os outros nomes em captura real, no máximo 0,794 (Sierra contra Ana); o
  pior nome montado com letras reais, 0,831 (Anran contra Ana).
- **Margem vazia de 12 px** (em 2K) dos dois lados do modelo: impede que um pedaço de
  nome maior case ("RRA" de SIERRA, "ANR" de ANRAN).
- **Ana**: não há captura real dela como jogador. O modelo foi montado com o "A" e o "N"
  do "HANZO" de `2k/full1.png`. Ao conseguir uma captura, vale trocar o modelo pelo
  recorte real e adicioná-la a `NOMES_CURTOS` em `tests/test_player_hero.py`.
- Modelo ausente ou abaixo do limiar: segue para o OCR, como antes.

**A cascata de leituras (`_OCR_RECIPES`, v1.2.15)**: cada tentativa é um trio
`(pré-processo, psm, limiar)` e a execução **para na primeira** que devolve um
nome acima do seu limiar — no caminho feliz o custo continua sendo **uma** chamada
ao Tesseract.

| # | Pré-processo | `psm` | Limiar |
|---|---|---|---|
| 1 | `map_detect.preprocess_for_ocr` (autocontraste global + 2×) | 7 (linha) | `MIN_CONFIDENCE` = 60 |
| 2 | `_local_contrast_binary` (CLAHE + Otsu + margem branca, 3×) | 7 (linha) | `MIN_CONFIDENCE_FALLBACK` = 80 |
| 3 | `_local_contrast_binary` | 11 (esparso) | `MIN_CONFIDENCE_FALLBACK` = 80 |

A tentativa 1 é **exatamente** a leitura de sempre, com o mesmo limiar: a cascata
é aditiva, nenhuma captura que já funcionava passa a depender de um pré-processo
alternativo. As tentativas 2 e 3 existem por causa da fixture `2k/full2.jpg`
(jogador de **Mei**), em que o pré-processo padrão devolve **string vazia** — ver
[Pontos que podem confundir](#pontos-que-podem-confundir).

**Por que o limiar dos alternativos é mais alto (80)**: se o pré-processo
calibrado não achou nome nenhum, a leitura é difícil, e **sobrescrever a role
manual com um palpite marginal é pior do que cair no fallback**. Nas 9 fixtures,
quando um recipe alternativo lê o nome **certo** ele marca 91–100 (Mei 100, D.Va
100, Hanzo 100, Mizuki 91); quando **erra**, marca no máximo 55 (Sombra 50,
Symmetra 53, Bastion 46). 80 fica no meio de uma faixa vazia larga.

**O que `_local_contrast_binary` faz, e por quê**: o pré-processo padrão estica o
contraste do recorte **inteiro de uma vez**. Quando o recorte é quase todo preto e
tem um único ponto muito claro — o badge de role, que em algumas telas é o pixel
mais brilhante — o autocontraste global é dominado por esse ponto e as hastes
finas do nome em itálico continuam **cinza**; o Tesseract binariza esse cinza
contra o fundo e não acha texto nenhum. O CLAHE equaliza o contraste **por
ladrilho** (o brilho do badge deixa de afetar a vizinhança do nome), o Otsu corta
pelo histograma já equalizado, e a inversão entrega **texto preto sobre fundo
branco**, o formato em que o Tesseract foi treinado. O upscale entra **antes** da
binarização (interpolar tons dá bordas mais suaves do que ampliar pixels já
binários) e a margem branca de 25 px é a *quiet zone* que o Tesseract espera ao
redor do texto.

**O que `_strip_upper` descarta, e por quê**: a região do nome inclui o **badge de
role**, que o OCR sempre transforma em algum lixo. Duas limpezas, cada uma
respondendo a um modo de falha real (ver
[Pontos que podem confundir](#pontos-que-podem-confundir)):

1. **Pontuação** (`. : ' \``, a constante `core.heroes.HERO_NAME_PUNCTUATION`, a
   mesma que `normalize_hero_name` usa), removida dos **dois lados** da
   comparação — v1.2.12. Não é informação que o OCR produza de forma confiável (o
   Tesseract praticamente nunca enxerga o ponto de `"D.Va"`) e, em nomes
   **curtos**, cada caractere ilegível custa muitos pontos no `token_set_ratio`.
2. **Tokens sem nenhum alfanumérico** (`&`, `@`, `@&`), removidos do texto do OCR
   — v1.2.13. Quando o badge não gruda no nome, ele vira um token próprio que
   **infla o comprimento da frase** e derruba o ratio. Nenhum nome canônico tem
   token puramente simbólico, então esse filtro nunca altera o lado dos
   candidatos.

Com as duas, todos os heróis de `HEROES_ROLES` marcam **100** quando o nome é
lido limpo (antes o
pior caso era D.Va em 85.7 e `Soldier: 76` em 95.2) e continuam acima do limiar
com o badge ao lado — a folga é o que absorve os erros de caractere.

**Por que OCR do nome, e não template matching contra `assets/heroes/2k`**: a arte
do retrato **grande** da scoreboard tem enquadramento/zoom diferentes do busto
pequeno (84×80) do banco do lineup, então o template matching é **não confiável**
para esse recorte (em capturas reais o herói correto some no meio do ranking de
similaridade). O nome em texto é lido de forma robusta pelo OCR já existente
(validado nas **9** fixtures de 720p/1080p/2K).

#### `infra/ocr_backends.py`

Backends de OCR plugáveis, selecionados pela env `OWPICK_OCR_BACKEND`:
`tesseract` (default — `assets/ocr/tesseract.exe` + `tessdata/`, embutidos) e
`windows` (`Windows.Media.Ocr` via `winsdk`, **experimental**, grupo opcional
`ocr-win`; fallback automático para o Tesseract se indisponível).

`run_ocr(img, psm=DEFAULT_PSM)` aceita o **modo de segmentação de página** do
Tesseract: `DEFAULT_PSM = 7` (uma linha de texto) é o formato dos dois recortes do
OWPick e continua sendo o padrão; `SPARSE_PSM = 11` (texto esparso) é usado pela
última tentativa de leitura do nome do herói. O parâmetro é **ignorado** no
backend do Windows, que faz o próprio layout analysis e não expõe equivalente.

#### `infra/perf.py`

Ajuste de **consumo de recursos** e instrumentação de tempo. Vive em `infra`
porque é I/O com o SO (Win32) e com o OpenCV. Tudo é *best-effort*: qualquer
falha é silenciosa e o app segue normalmente.

| Função | Descrição |
|---|---|
| `set_below_normal_priority()` | Coloca o processo em `BELOW_NORMAL_PRIORITY_CLASS` (`SetPriorityClass`) |
| `limit_opencv(threads, disable_opencl)` | `cv2.setNumThreads(threads)` + `cv2.ocl.setUseOpenCL(False)`; `threads <= 0` deixa o OpenCV decidir. Import de `cv2` **tardio** |
| `tune_runtime(low_priority, opencv_threads)` | Aplica os dois no boot, a partir do `settings.json` (chamado por `ui.console.main`) |
| `stage(nome, enabled)` | Context manager que loga o tempo de parede de uma etapa em DEBUG; **no-op** quando `enabled=False` |
| `process_rss_mb()` | Memória residente do processo (psapi via `ctypes`), para o log de debug |

> **Armadilha do `ctypes`** (coberta por teste de regressão): `argtypes`/`restype`
> explícitos **não são opcionais** aqui. Sem eles o retorno de
> `GetCurrentProcess()` é tratado como C `int` e o pseudo-handle chega
> **truncado** em 32 bits nas APIs que esperam um `HANDLE` de 64 bits — o
> `SetPriorityClass` falha com `ERROR_INVALID_HANDLE` **silenciosamente** e o app
> segue achando que ajustou a prioridade.

#### `infra/datasource.py`

Leitura/cache dos dados do modelo (tudo `lru_cache`):

| Função | Fonte |
|---|---|
| `get_ally_matrix()` / `get_enemy_matrix()` | `data/synergies.csv` / `data/counters.csv` (o runtime lê **apenas** os CSVs; a edição é nos `.xlsx` + `tools/xlsx_to_csv.py`) |
| `read_stats_inputs()` | `stats_inputs.csv` — **override do usuário** em `%APPDATA%\OWPick` tem prioridade sobre o embutido (`stats_source_path`); `refresh_stats_cache()` invalida após atualização |
| `load_layout()` / `load_capture_config()` | `data/layouts/ow_hero_select.json` (geometria de captura + âncoras da região do mapa) |
| `load_duo_rules()` / `read_duo_rules_data()` | `data/dps_duo_rules.json`: regras prontas (`core.duo.parse_duo_rules`) / JSON cru para o validador. Se a leitura falhar, `load_duo_rules` avisa e devolve regras **vazias**: o ranking segue, sem a coluna DUO e sem o termo de dupla na ameaça |

#### `infra/validation.py`

Validação dos dados na carga com **aviso claro do que falta**: `validate_matrix`
(linhas E colunas ≡ `HEROES_ROLES` — pega órfãos/typos), `validate_stats` (todos
os mapas × roles), `validate_templates` (retratos 720p/2k + ícone de ban para todo
herói), `validate_duo_rules` (regras de dupla: cada eixo cobre os DPS sem herói em
duas classes, Flanker dentro do Médio, cada tank em exatamente uma regra, pares e
trios só com classes, suportes e tanks válidos), `validate_all` + `report_problems`.
Roda nos testes e no boot com `--debug`.

`validate_matrix(matrix, name, columns=None)` confere as **colunas** contra o
**cabeçalho real** do CSV (`columns`, passado pelo `validate_all`) e não contra os
valores presentes na matriz normalizada — v1.2.14. Motivo: `build_matrix_dict`
descarta células vazias, então um herói com a coluna inteiramente vazia sumiria da
matriz e seria acusado de "ausente" (falso positivo em qualquer herói novo ainda
[sem dados](#herói-sem-dados-linhacoluna-vazia-e-winrate-0)). Sem o parâmetro, o
comportamento herdado (inferir pelos valores) continua — é o que as matrizes
sintéticas dos testes usam. O que o validador **detecta** não mudou: coluna
órfã/typo e herói realmente fora do cabeçalho seguem sendo reportados.

#### `infra/stats_update.py`

`update_stats(report)`: opção 4 do menu — **baixa** o `stats_inputs.csv` publicado
(GitHub raw, `STATS_CSV_URL`; override via `settings.stats_url`), valida as colunas
mínimas, grava de forma atômica no **override do usuário** e invalida o cache.
Usa só stdlib (`urllib`) + pandas → funciona no **executável congelado sem nenhuma
dependência externa** (sem Playwright/navegador/código-fonte). O usuário só baixa o
app e atualiza. Publicação (autor): regenerar `data/stats_inputs.csv` com
`tools/coletar_stats3.py` (ver [Stats de meta](#stats-de-meta-mestre--gm-estimador-bayesiano))
e commitar na main, junto com `data/stats_history/`. Falha de rede/CSV inválido → aviso
claro e as stats atuais são preservadas.

#### `infra/storage.py`

Persistência em texto: arquivos do **usuário** (`Roles.txt`, `ALL/DPS/SUP/TANK.txt`
em `%APPDATA%\OWPick`) e artefatos do **fluxo CLI** (`lineup.txt`, `bans.txt`,
`current_map.txt` no cache). `read_role`/`write_role` (validação `VALID_ROLES`),
`read_playable_heroes`, `load_favorites`/`save_heroes_to_files`,
`read/write_lineup|bans|current_map`.

`sync_role_files(role_of)` (v1.2.16) refaz `DPS/SUP/TANK.txt` a partir do `ALL.txt`
com a role **atual** de cada herói. Os arquivos por role são derivados no momento
em que os favoritos são salvos, então um herói que muda de role numa atualização
ficaria no arquivo errado (a Sombra favorita apareceria no ranking de DPS e
sumiria do de Suporte). Roda no boot, só grava quando algo mudou e não toca em
nada se o `ALL.txt` estiver ausente, vazio ou ilegível; um arquivo por role
corrompido é regenerado.

#### `infra/resources.py`

`resource_path(rel)`: resolve recursos pela **raiz do repositório** em dev
(independente do CWD) e por `sys._MEIPASS` no exe. `APP_USER_MODEL_ID`
(`"DaviGiuberti.OWPick"`) + `configure_windows_app_identity()` (identidade na
taskbar — ver seção do ícone).

#### `infra/updater.py`

| Função | Descrição |
|---|---|
| `get_local_version()` | Lê `version.txt` embutido no pacote |
| `_parse_version(v)` | `"1.2.3"` → `(1, 2, 3)` (comparação numérica) |
| `_fetch_version_info()` | Baixa `version.json` (URL padrão ou override do settings; timeout 6s) |
| `_evaluate_update()` | Núcleo: `{version, download_url, notas}` se remota > local, senão `None` |
| `check_for_updates(ask)` | Fluxo bloqueante (CLI/testes; `ask` injetável) |
| `start_background_check(on_available)` | Checagem **não bloqueante** (thread daemon); publica `pending_update` |
| `apply_pending_update()` | Aplica o update pendente (comando `update`/ao fechar) |
| `_apply_update(url)` / `_build_update_bat(...)` | Baixa o `.zip`, extrai e gera o `.bat` de **update seguro** (testável) |
| `cleanup_old_backup()` | Apaga `OWPick.old` no boot (confirma o sucesso do update) |

O fluxo completo (rollback + não bloqueante) está descrito na seção
[Auto-update](#auto-update).

---

### `ui/` — console (a ÚNICA camada que imprime)

#### `ui/console.py`

`main()` (boot): identidade Windows → `paths.ensure_dirs` + migração →
`updater.cleanup_old_backup` → settings + logging → `storage.sync_role_files`
(favoritos por role com a role atual) → validação de dados (só `--debug`) → `updater.start_background_check` → role/favoritos se ausentes →
registra a hotkey → `input_loop` em thread daemon.

Menu: `2` role · `3` favoritos · `4` atualizar stats · `5` hotkey · `6` explicação
do ranking · `7` perfis · `8` preset de pesos · `sim ...` simulação · `update`
aplicar update pendente · `exit`. `IN_MAIN` bloqueia a hotkey durante subcomandos; cooldown de 1s evita
disparo duplo. Combinações **com TAB** usam `keyboard.hook()` + `HotkeyDetector`
(o `RegisterHotKey` do Windows não aceita TAB); as demais, `keyboard.add_hotkey`.

#### `ui/ranking_view.py`

Apresentação `rich` do `RankingResult`: tabela com cores por role (DPS/TANK/SUP),
colunas `MAP META | COUNTER | SYNERGY | DUO | TOTAL` (a `DUO`, da regra de dupla,
aparece sempre, mesmo zerada), top-3 em negrito, barra proporcional ao score,
painel do ranking de ameaças, spinner durante o pipeline e explicações do top-3
(`settings.explain_ranking`).

**Destaque por preset (v1.2.11)** — o nome do herói líder da coluna que o preset
ativo prioriza é pintado em **laranja** (`HIGHLIGHT_STYLE = "bold orange1"`),
segundo o mapa `PRESET_HIGHLIGHT_FIELD`:

| Preset ativo (`settings.weights_preset`) | Coluna destacada |
|---|---|
| **Counter-first** | maior `COUNTER` |
| **Meta-first** | maior `MAP META` |
| **Conforto+** | maior `SYNERGY` |
| **Equilibrado** | nenhum destaque especial |

A coluna `DUO` não é destacada em nenhum preset.

É **só apresentação**: a coluna vem pronta da `Recommendation`, o herói continua
na mesma posição e nada é recalculado, reordenado ou reponderado.

#### `ui/roles.py` / `ui/favorites.py`

Menus com **fonte de input injetável** (default real: `msvcrt.getch()`/`input()`).
Roles: `1`=ALL, `2`=TANK, `3`=SUP, `4`=DPS → `storage.write_role`. Favoritos:
fuzzy match por `rapidfuzz` (`FUZZY_MIN_SCORE = 40`), adds em lote por role,
persistência via `storage.save_heroes_to_files`.

#### `ui/hotkey.py`

Hotkey configurável: `HotkeyDetector` (última tecla dispara, demais seguradas —
semântica do TAB+1), `capture_combo` (teclas exibidas em tempo real),
`validate_combo`, `executar` (confirmar/voltar ao padrão; persiste no settings).

#### `ui/sim.py`

Modo manual/simulação: `sim mapa=Ilios inimigos=Tracer,Winston aliados=Mei`
(chaves PT e EN; nomes com espaço suportados). Fuzzy de herói reutiliza
`favorites.find_best_match`; de mapa, `map_detect.identify_map` (aliases PT-BR
grátis; limiar próprio 60). Executa **apenas** `pipeline.rank` (zero captura) e
renderiza com a mesma `ranking_view`.

#### `ui/profiles.py`

Múltiplos perfis (perfil = role + favoritos + preset de pesos + tier de stats):
`save_profile` fotografa o estado atual; `apply_profile` aplica **pelos
mecanismos existentes** (`storage.write_role`, `save_heroes_to_files`, settings);
`delete_profile`; menu `executar` com input injetável. `set_weights_preset(name)`
troca o preset corrente e o **vincula ao perfil ativo** (se houver), preservando a
escolha ao alternar perfis.

#### `ui/weights.py`

Menu da opção 8: mostra o preset atual, lista os presets (rótulos em
`core.scoring.PRESET_LABELS`) e aplica a escolha via
`profiles.set_weights_preset` — a troca fica **vinculada ao perfil ativo**. Input
injetável para testes.

---

### `tools/` — ferramentas de desenvolvimento (NÃO empacotadas)

| Ferramenta | Descrição |
|---|---|
| `coletar_stats.py` | Scraper Playwright (owtics.gg) → `stats_inputs.csv`. `argv[1]` = destino (o app passa o override do usuário); `argv[2]`/`argv[3]` = região/tier. Estratégias: JS direto → XHR interceptado → regex no texto |
| `coletar_stats2.py` | Scraper **alternativo e independente** → mesmo `stats_inputs.csv`, coletado do site **oficial da Blizzard** (`overwatch.blizzard.com/en-us/rates/`). **Sem Playwright**: os dados vêm embutidos no HTML (SSR) como JSON HTML-escapado (`"cells":{"name",…,"winrate",…,"pickrate",…}`) — GET `urllib` + des-escape + regex/`json`. Locale `en-us` para casar os nomes canônicos; slugs do projeto = slugs da Blizzard, **exceto** o Watchpoint: Grímsvötn (`grimsvotn` na Blizzard, via `BLIZZARD_SLUGS` — slug desconhecido cai em silêncio no agregado de todos os mapas, o que aconteceu da v1.2.16 à v1.2.18). Herói sem dados vem como `-1` e sai como célula vazia (até a v1.2.18 o `-1` quebrava o regex e o herói seguinte perdia o dado). `argv[1]` = destino; `argv[2]`/`argv[3]` = região/tier (aliases dos códigos do settings). `banrate` ignorado; página 200 sem dados vira aviso claro |
| `coletar_stats3.py` | **Coletor usado na publicação** do `stats_inputs.csv` (v1.2.19). Reusa download/parse/URLs do `coletar_stats2` e baixa Mestre, GM e todos os ranks da região-alvo + Mestre/GM das regiões auxiliares, guarda cada coleta em `data/stats_history/<início-do-patch>_<região>.json` e gera o CSV pelo `stats_bayes`. Opções: `--regiao`, `--regioes-aux`, `--inicio-patch` (padrão: lido das patch notes), `--sem-coleta`, `--sem-historico`, `--meia-vida`. Ver [Stats de meta](#stats-de-meta-mestre--gm-estimador-bayesiano) |
| `stats_bayes.py` | Estimador bayesiano (puro, só numpy) de winrate/pickrate por mapa em Mestre + GM: ruído amostral, desvios verdadeiros e deriva das fontes antigas/de outras regiões estimados por máxima verossimilhança. Ver [Stats de meta](#stats-de-meta-mestre--gm-estimador-bayesiano) |
| `xlsx_to_csv.py` | Converte as matrizes de **edição** (`heroes ally.xlsx`/`heroes enemy.xlsx`) nos CSVs lidos em runtime (`synergies.csv`/`counters.csv`) — rodar antes de cada release com mudança de dados. `preserve_integers` converte as colunas para o dtype nullable `Int64` antes de gravar: uma célula vazia vira `NaN`, o pandas promoveria a coluna a `float64` e o CSV passaria a ter `1.0` onde sempre houve `1` |
| `enemy_mult.py` | Diagnóstico de threat weight (consumidor do core). **Atenção**: lê o lineup com perspectiva **invertida** (do ponto de vista do herói inimigo avaliado) — intencional |
| `bump.py` | `python tools/bump.py X.Y.Z`: grava `version.txt` e insere o cabeçalho no `CHANGELOG` (o `version.json` é atualizado pelo workflow de release) |
| `resolucao.py` | Seletor visual de coordenadas (Tkinter) — uso em recalibração de layout |

---

## Dados do Jogo

### Heróis Suportados (55 total)

| Role | Heróis |
|---|---|
| **DPS** (24) | Anran, Ashe, Bastion, Cassidy, Echo, Emre, Freja, Genji, Hanzo, Hudson, Junkrat, Mei, Pharah, Reaper, Shion, Sierra, Sojourn, Soldier: 76, Symmetra, Torbjörn, Tracer, Vendetta, Venture, Widowmaker |
| **TANK** (15) | D.Mon, D.Va, Domina, Doomfist, Hazard, Junker Queen, Mauga, Orisa, Ramattra, Reinhardt, Roadhog, Sigma, Winston, Wrecking Ball, Zarya |
| **SUP** (16) | Ana, Baptiste, Brigitte, Doctrine, Illari, Jetpack Cat, Juno, Kiriko, Lifeweaver, Lúcio, Mercy, Mizuki, Moira, Sombra, Wuyang, Zenyatta |

> **D.Mon** entrou na v1.2.14 com a linha/coluna **vazias** nas duas matrizes. Na
> **v1.2.16** elas foram preenchidas por pesquisa (ver
> [Tabela da D.Mon](#tabela-da-dmon-pesquisa-v1216)) e o ícone de ban foi gerado.
> Na **v1.2.18**, depois dos nerfs da Season 5, a tabela foi revisada (ver
> [Revisão pós-Season 5](#revisão-pós-season-5-v1218)).
> O `stats_inputs.csv` teve winrate/pickrate `0.00` provisórios até a v1.2.16; desde
> a v1.2.17 tem os dados reais dela.
>
> **Doctrine (v1.2.16)** — Suporte novo da Season 5. Entrou com só o bloco SUP × SUP
> das sinergias (categoria Flex, igual à Kiriko) e o cruzamento com a D.Mon; as
> stats ficaram **vazias** até a v1.2.17, que trouxe os dados da Season 5 (ver
> [Herói sem dados](#herói-sem-dados-linhacoluna-vazia-e-winrate-0)). Na **v1.2.18**,
> a linha e a coluna de **counters** foram preenchidas por pesquisa (ver
> [Tabela do Doctrine e da Sombra](#tabela-do-doctrine-e-da-sombra-pesquisa-v1218)). As
> sinergias dele com DPS e Tanks foram preenchidas à mão pelo autor (fora da
> pesquisa).
>
> **Sombra (v1.2.16)** passou de **DPS para Suporte** (rework da Season 5). As
> stats ficaram vazias até a v1.2.17 (os números antigos eram da Sombra DPS, outro kit), as
> matrizes ficaram só com o bloco SUP × SUP (categoria Meio, igual à Mizuki) e o
> cruzamento com a D.Mon, e os templates do lineup foram para `sup/`. Ver
> [Mudança de role de um herói](#mudança-de-role-de-um-herói). Na **v1.2.18**, os
> **counters** (contra todos) e as **sinergias contra DPS e Tanks** foram
> preenchidos por pesquisa (ver
> [Tabela do Doctrine e da Sombra](#tabela-do-doctrine-e-da-sombra-pesquisa-v1218)).
>
> **Hudson (v1.2.19)** — DPS novo da Season 6 (8/12/2026). Entrou completo: classes
> de dupla definidas pelo autor (**Médio**, **Flex** e **flanker**, as mesmas do
> Genji), `Y(Mercy, Hudson) = −2`, counters contra todos e sinergias contra Tanks e
> Suportes por pesquisa (ver [Tabela do Hudson](#tabela-do-hudson-pesquisa-v1219)),
> templates do lineup tirados de um replay em 2K, ícone de ban e stats nos 31 mapas.
> Como não há patch anterior dele, as stats vêm do alto rank do patch atual e da
> âncora de todos os ranks (ver [Stats de meta](#stats-de-meta-mestre--gm-estimador-bayesiano)).

### Herói sem dados (linha/coluna vazia e winrate 0)

Um herói recém-lançado entra no OWPick **antes** de existir dado confiável sobre
ele. O projeto trata isso como estado normal, sem caminho de código especial:

| Onde | Representação | Efeito no modelo |
|---|---|---|
| `heroes ally.xlsx` / `heroes enemy.xlsx` (→ CSVs) | linha e coluna presentes no cabeçalho, **células vazias** | `build_matrix_dict` descarta NaN ⇒ a chave nem entra no dicionário ⇒ `C(h,e)` e `Y(h,a)` valem **0** nos dois sentidos, e nenhuma razão aparece na explicabilidade |
| `stats_inputs.csv` (casos do Doctrine e da Sombra Suporte, v1.2.16) | linha por mapa com **winrate/pickrate vazios** (o que os scrapers gravam) | `dropna(subset=["winrate"])` descarta a linha ⇒ herói sem `MetaStrength` (chave ausente = 0.0) e **sem efeito** na média/desvio da role |
| `stats_inputs.csv` (caso da D.Mon, v1.2.14) | winrate **`0.00`** e pickrate **`0.00`** | pickrate 0 ⇒ `conf = pr/(pr+k0) ≈ 0.014` ⇒ MetaStrength do próprio herói ≈ −0.11 (neutro). **Mas** o 0 entra na média/desvio da role: veja o aviso abaixo |
| `assets/heroes/bans/` | ícone ausente | `match_bans` nunca aponta o herói como banido (ele não é removido do ranking se for banido). Nada quebra; o validador reporta a ausência |

> **Winrate `0` não é o mesmo que winrate vazio.** `load_meta_strength` calcula
> `wr̄_role` e `σ_role` sobre **todas** as linhas com winrate preenchido. Um `0`
> no meio de winrates de ~45–60% infla o `σ` da role e **comprime o z-score de
> todos os heróis dela** (com a D.Mon: Orisa em Ilios sai de −2.06 para −0.52;
> Winston em Antarctic Peninsula, de −1.52 para −0.47 — DPS e SUP não são
> afetados). Nos mapas que já vêm sem dados nenhum efeito existe, porque nenhuma
> linha sobrevive ao `dropna`. Se a intenção for "sem dados", a representação
> **neutra** é a **célula vazia**; o `0` é um valor de winrate como outro
> qualquer para a estatística por role.

> **Desde a v1.2.19 o `stats_inputs.csv` publicado não tem célula vazia nem
> winrate cru de 0 ou 100.** Ele é gerado pelo `tools/coletar_stats3.py`, cujo
> estimador preenche todo herói × mapa (sem dado no alto rank, o valor cai na âncora
> de todos os ranks; ver [Stats de meta](#stats-de-meta-mestre--gm-estimador-bayesiano)).
> As linhas da tabela acima continuam valendo para um CSV gerado pelos scrapers
> crus (`coletar_stats.py`/`coletar_stats2.py`) ou para um override antigo do usuário.

### Classes de DPS e regras por tank (coluna DUO)

Desde a **v1.2.17** a matriz de sinergias não tem valores entre dois DPS: o bloco
DPS × DPS de `data/heroes ally.xlsx` está **vazio** (só a diagonal ficou). No lugar
dele, a **dupla de DPS** do seu time ganha ou perde prioridade conforme o **tank
inimigo**. Classes, regras e valores ficam em `data/dps_duo_rules.json`, lido por
`infra/datasource.load_duo_rules` e conferido por `infra/validation.validate_duo_rules`.
A lógica fica em `core/duo.py`.

**Classes** — dois eixos, e cada um cobre os 24 DPS:

| Eixo | Classe | Heróis |
|---|---|---|
| dano | **Forte** | Ashe, Bastion, Cassidy, Emre, Hanzo, Junkrat, Reaper, Sierra, Sojourn, Soldier: 76, Symmetra, Torbjörn |
| dano | **Médio** | Anran, Echo, Freja, Genji, Hudson, Mei, Pharah, Shion, Tracer, Vendetta, Venture, Widowmaker |
| estilo | **Hitscan** | Ashe, Bastion, Cassidy, Emre, Sierra, Sojourn, Soldier: 76, Widowmaker |
| estilo | **Flex** | Anran, Echo, Genji, Hanzo, Hudson, Junkrat, Mei, Pharah, Vendetta, Venture |
| estilo | **Os dois** | Freja, Reaper, Shion, Symmetra, Torbjörn, Tracer |

A **Flanker** (Anran, Genji, Hudson, Shion, Tracer, Vendetta, Venture) é registrada como
subconjunto do Dano Médio e ainda **não** tem efeito no score. O Hudson (v1.2.19)
tem as mesmas classes do Genji.

**Regras por tank inimigo** — valor da dupla. O par não tem ordem, e par ausente
vale 0:

| Tank inimigo | Eixo | +2 (sobe) | 0 | −2 (desce) |
|---|---|---|---|---|
| D.Mon, Mauga, Orisa, Ramattra, Reinhardt, Roadhog, Winston, Zarya — *ruim contra dupla de Dano Forte* | dano | Forte+Forte | Forte+Médio | Médio+Médio |
| D.Va, Domina, Doomfist, Hazard, Junker Queen, Wrecking Ball — *ruim contra dupla mista* | estilo | mista: Hitscan+Flex, ou qualquer dupla com um "Os dois" | — | Hitscan+Hitscan, Flex+Flex |
| Sigma — *forte contra dupla de Hitscan* | estilo | — | as demais | Hitscan+Hitscan |

- **"Os dois" é coringa na mista**: completa o estilo que faltar (com Hitscan, com
  Flex ou com outro "Os dois"). Para o Sigma, porém, **não** conta como Hitscan.
- **Trio com a Zenyatta** (+2, somado ao da dupla): dupla Forte+Forte + Zenyatta,
  contra os 8 tanks da primeira linha (D.Mon incluída).

**Onde entra**:

| Onde | Quando vale | Efeito |
|---|---|---|
| Coluna `DUO`, jogando de **DPS** | candidato DPS, exatamente **1 DPS aliado** e **1 tank inimigo** | valor da dupla candidato + DPS aliado; mais **+2** do trio se os dois são Forte, a Zenyatta é aliada e o tank está na lista |
| Coluna `DUO`, jogando de **Suporte** | Zenyatta candidata, exatamente **2 DPS aliados**, ambos Forte, e **1 tank inimigo** da lista | **+2** do trio (a regra da dupla não vale para candidatos de Suporte) |
| **Enemy Threat**, jogando de **Suporte ou Tank** | exatamente **2 DPS aliados** (a dupla já formada) e **1 tank inimigo** | o `raw` do tank recebe `−λ·D(e)`, onde `D(e)` é o valor da dupla aliada, mais +2 do trio se a Zenyatta é aliada |

Fora disso a regra vale **0**: Fila Aberta (ALL), DPS aliado ou tank inimigo não
identificado, 2+ DPS aliados no ranking, 2+ tanks inimigos. No **6v6** são sempre 2
tanks inimigos, então a coluna `DUO` aparece zerada (decisão do autor, 18/12/2026:
a regra é só do 5v5). Jogando de DPS a
ameaça não muda, porque a dupla depende do candidato e o `w_e` é um número por
inimigo, calculado antes dos candidatos.

**Pesos**: `DUO(h) = β_duo · (dupla + trio)`, com `β_duo = 1.0` nos quatro presets
(ajustável via `custom_weights`). O valor entra **direto**, sem multiplicar pela
ameaça do tank. A ameaça usa o **λ do preset**: a dupla conta como mais um counter
entre o tank e o seu time. Por isso `β_duo = 0` zera a coluna `DUO`, mas **não** o
termo da ameaça.

**Explicação** (opção 6 do menu): as razões da dupla vêm depois das sinergias e
antes do mapa, com o valor já ponderado. A classe do candidato vem primeiro:
`dupla Forte+Forte com Cassidy contra Mauga (+2.00)`,
`dupla Flex+Hitscan com Ashe contra D.Va (+2.00)`,
`trio com Zenyatta contra Mauga (+2.00)` e, para a Zenyatta candidata,
`trio com Cassidy e Ashe contra Mauga (+2.00)`.

Exemplos (Equilibrado, mapa desconhecido):

| Cenário | Efeito |
|---|---|
| Mauga inimigo, Cassidy aliado | Forte (Ashe, Sojourn, Hanzo…) `DUO` +2; Médio (Genji, Mei, Widowmaker…) 0 |
| O mesmo, com a Zenyatta aliada | Ashe `DUO` +4 |
| D.Va inimiga, Ashe aliada | Genji, Hanzo, Reaper +2; Cassidy, Widowmaker −2 |
| Sigma inimigo, Soldier: 76 aliado | Ashe, Cassidy, Widowmaker −2; Hanzo, Reaper 0 |
| Jogando de Suporte com Cassidy + Ashe, contra Mauga | `raw` do Mauga −0.5 (×0.84 isolado); com a Zenyatta aliada, −1.0 (×0.71) |

**Valores individuais tank × DPS** não ficam na regra de dupla: moram na matriz de
**counters**, na convenção "+ = o tank leva vantagem" (`C(Tank, DPS) = v` e
`C(DPS, Tank) = −v`). A v1.2.17 gravou sete pares, nos dois sentidos:

| Par | `C(Tank, DPS)` |
|---|---|
| D.Va × Bastion, Hanzo, Junkrat, Soldier: 76 | +2 → **+1** |
| D.Va × Sierra | 0 → **+1** |
| Zarya × Mei | −2 → **−1** |
| Sigma × Hanzo | 0 → **+1** |

> **Histórico**: da v1.2.12 à v1.2.16 o bloco DPS × DPS vinha de quatro categorias
> (Hitscan, Meio Hitscan, Flex, Meio Flex, com valores −6/−2/+2/0 e a Tracer +2 com
> todos), tinha peso fixo `beta_syn_dps_dps = 0.65` e ficava fora do Enemy Threat.
> As três coisas saíram na v1.2.17. A **Sombra** era Flex até a v1.2.15; desde a
> v1.2.16 segue as [Categorias de Suporte](#categorias-de-suporte-sinergias-sup--sup).

> Ao adicionar um **DPS** novo, ponha-o em uma classe de cada eixo (e na Flanker, se
> for o caso); o validador acusa DPS sem classe. Um **tank** novo precisa entrar em
> exatamente uma regra e, se fizer sentido, na lista do trio. `tests/test_duo.py`
> confere classes, regras, trio, validação e o efeito no ranking e na ameaça.

### Categorias de Suporte (sinergias SUP × SUP)

As sinergias **entre dois suportes** em `data/heroes ally.xlsx` saem de uma
classificação por **estilo de suporte**. A divisão já existia nos valores da
planilha; a v1.2.16 a registrou aqui e mudou um valor da tabela.

| Categoria | Heróis |
|---|---|
| **Flex Sup** | Ana, Baptiste, Doctrine, Kiriko, Moira |
| **Main Sup** | Brigitte, Jetpack Cat, Lúcio, Mercy, Zenyatta |
| **Meio do caminho** | Illari, Juno, Lifeweaver, Mizuki, Sombra, Wuyang |

Valor da sinergia por par de categorias (**tabela simétrica** — o valor é gravado
nas duas células, `Y(h,a)` e `Y(a,h)`):

| | Flex | Main | Meio |
|---|---|---|---|
| **Flex** | −2 | +2 | +2 |
| **Main** | +2 | −12 | −8 |
| **Meio** | +2 | −8 | −4 |

- **Meio × Flex** valia **0** até a v1.2.15 e passou a **+2** nos dois sentidos:
  um suporte "meio do caminho" funciona bem ao lado de um Flex.
- Dois do mesmo estilo se anti-sinergizam (Flex × Flex −2, Main × Main −12, Meio
  × Meio −4) — o par disputa a mesma função no time.
- A diagonal continua em −11 e é ignorada pelo scoring.
- **Doctrine** (v1.2.16) é Flex: a linha/coluna SUP × SUP dele é a da Kiriko, com
  Doctrine × Kiriko = −2. **Sombra** (v1.2.16) é Meio: a dela é a da Mizuki.
- No **Counter-first** esses pares usam `beta_syn_sup_sup` (0.65); nos demais
  presets, o `β_syn` do preset — ver a exceção SUP × SUP no
  [Modelo de Scoring](#modelo-de-scoring). No Enemy Threat, pares SUP × SUP não
  contam.

> Ao adicionar um Suporte novo, coloque-o em uma das três categorias e preencha o
> bloco SUP × SUP dele conforme a tabela (linha **e** coluna). `tests/test_suportes.py`
> confere os 16 × 16 pares contra a tabela.

### DPS prioritário (sinergia Mercy × DPS)

A linha `Y(Mercy, <DPS>)` de `data/heroes ally.xlsx` é uma **escala própria**
(v1.2.13): mede o quanto aquele DPS aproveita o "pocket" da Mercy — dano
amplificado, sustain e mobilidade do *guardian angel*.

| Valor | Heróis |
|---|---|
| **+2** | Pharah, Sojourn, Ashe, Freja, Echo |
| **+1** | Sierra, Emre, Cassidy, Soldier: 76 |
| **0** | Torbjörn, Hanzo |
| **−2** | Anran, Bastion, Genji, Hudson, Junkrat, Mei, Reaper, Shion, Symmetra, Tracer, Vendetta, Venture, Widowmaker |

O Hudson entrou na faixa −2 na v1.2.19 (escolha do autor; não é DPS prioritário).
A Sombra saiu desta escala na v1.2.16: virou Suporte, e o par Mercy × Sombra agora
segue as [Categorias de Suporte](#categorias-de-suporte-sinergias-sup--sup) (Main ×
Meio = −8), sem o peso fixo de Mercy × DPS.

Os **9** heróis das duas primeiras faixas (`+2` e `+1`) — Pharah, Sojourn, Ashe,
Freja, Echo, Sierra, Emre, Cassidy, Soldier: 76 — são os **DPS prioritários**: a
mesma lista de heróis usada pelo ajuste de "pocket" do Enemy Threat. Todos os
pares Mercy × DPS entram no score com **peso fixo 1** (ver a
[exceção Mercy × DPS](#modelo-de-scoring)), e o `T_syn` da Mercy segue uma regra
a mais:

- **Nenhum DPS prioritário no time aliado** → todos os DPS presentes somam
  normalmente.
- **Ao menos um prioritário presente** → conta **só** o prioritário de **maior**
  `Y(Mercy, ·)`; **todos** os outros DPS (prioritários ou não) são descartados da
  soma. Empate entre prioritários: qualquer um deles serve — o total é o mesmo.

Motivo: a Mercy "pocketa" **um** DPS por partida, então um único par Mercy × DPS
deve pesar no score. Aliados **Tank e Suporte nunca** são afetados, e a regra vale
nos quatro presets. Exemplos (contribuição final de cada par):

| Time aliado | Contribuições | Por quê |
|---|---|---|
| Tracer, Hanzo | `−2` e `0` | nenhum prioritário — os dois somam |
| Pharah, Tracer | `+2` e `0` | Pharah (prioritária) descarta a Tracer |
| Pharah, Ashe | `+2` e `0` | empate em 2 — só um conta |
| Cassidy, Pharah | `0` e `+2` | vence o de maior valor (Pharah) |

> **Não confunda com o [Ajuste de Mercy "pocket"](#ajuste-de-mercy-pocket-aplicado-sobre-os-w_e-prontos)
> do Enemy Threat**: aquele é do lado **inimigo**, multiplica os `w_e` prontos
> (×1.5 / ×0.5), usa **ordem de prioridade fixa** e tem a exceção do Bastion. Este
> é do lado **aliado**, mexe no `T_syn` do ranking, **descarta** termos em vez de
> multiplicar e escolhe pelo **maior `Y(Mercy, ·)`**, não pela ordem. As duas
> regras compartilham só a lista de 9 heróis; são independentes.

### Tabela da D.Mon (pesquisa, v1.2.16)

A linha e a coluna da D.Mon, vazias desde a v1.2.14, foram preenchidas nas duas
matrizes a partir de pesquisa. Como os demais valores das planilhas são opinião
do autor, a conversão de dado externo para a escala inteira foi **calibrada
contra o que já estava preenchido**, não escolhida à mão.

**Kit relevante** (Season 5): Tank *Stalwart* (−40% de knockback e slow), sabre
corpo a corpo (60 de dano, 5,5 m), Power Barrier frontal (650; o melee a
atravessa), Propulsors (dash **só horizontal** — sem alcance vertical), Surging
Strike (avanço com knockback), Fusion Repeater (metralhadora curta) e o ult Limit
Break (corte em área, sobrevida e debuff que **amplifica o dano** recebido pelos
inimigos). Perfil do counterwatch: Poke 20% / **Rush 100%** / Dive 50%.

**Counters** (`heroes enemy.xlsx`):

- Fonte: o *counter rating* do counterwatch.gg contra a D.Mon (coleta da v1.2.16:
  149 mil partidas, todas as ranks; a [revisão](#revisão-pós-season-5-v1218) usou a
  coleta de 13/11), que cobre os 53 outros heróis. O rating é
  antissimétrico entre páginas (Reinhardt → D.Mon +1.4, D.Mon → Reinhardt −1.4),
  como a matriz.
- Calibração: o mesmo rating foi coletado para **9 tanques já preenchidos**
  (Reinhardt, Junker Queen, D.Va, Ramattra, Winston, Hazard, Sigma, Zarya, Orisa;
  441 pares, sem Roadhog/Sombra/Doctrine) e comparado com `C(X, Tank)` da
  planilha. A concordância é moderada (Spearman ≈ 0.40; quando os dois são ≠ 0, o
  sinal bate em ~80%) e a curva de erro é plana entre 2.5 e 4.0. Limiares de menor
  erro: `|rating| < 3.0 → 0`, `3.0 ≤ |rating| < 11.5 → ±1`, `≥ 11.5 → ±2`.
- `C(X, D.Mon)` = rating convertido e `C(D.Mon, X) = −C(X, D.Mon)`; o espelho
  D.Mon × D.Mon é 0.

| Quem countera a D.Mon (`C(X, D.Mon)`, após a revisão abaixo) | Valor |
|---|---|
| Mauga, Ramattra, Jetpack Cat, Bastion, Torbjörn, Zenyatta, Roadhog, Orisa, Pharah, Freja, Junkrat; por ajuste, Genji e Echo | +1 |
| Anran, Widowmaker, Lifeweaver, Mercy, D.Va, Kiriko, Venture, Brigitte, Soldier: 76, Winston, Shion, Illari, Sierra, Vendetta | −1 (a D.Mon leva vantagem) |
| Os outros 26 (inclusive Doctrine, Sombra e, por ajuste, Wrecking Ball) | 0 |

Nenhum rating atual chega a ±11.5 (o maior é o do Mauga, +10.5), então não há ±2.

**Sinergias** (`heroes ally.xlsx`) — não há rating público completo de duplas,
então a regra é:

1. **Evidência específica da D.Mon decide**, com o mesmo valor nos dois sentidos.
   Pontos: dado de dupla do counterwatch ("acima do esperado", ≥ 200 partidas por
   par) vale 2; cada guia vale 1 (allthings.how, playerauctions, esports.gg,
   mobalytics, bo3.gg, gamer.org, elevateboost.fr, overpicker). Soma ≥ 3 → **+2**;
   1–2 → **+1**; negativa → **−1**.
   - **+2**: Lúcio e Juno (speed boost para o engage), Tracer, Echo, Shion,
     Genji (seguem o dash; o Genji subiu na revisão).
   - **+1**: Ana, Mei, Sombra (dado de dupla), Anran, Freja, Zenyatta
     (peel para o Zen), D.Va (dupla MEKA, 6v6), Doctrine; na revisão, Baptiste
     e Pharah (dado de dupla).
   - **−1**: Ashe, Widowmaker ("o poke a deixa sozinha na linha de
     frente"), Junkrat, Jetpack Cat.
2. **Sem evidência**: média do que a planilha já dava aos 4 tanques de perfil mais
   próximo — **Junker Queen, Hazard, Mauga** (distância 30 no perfil
   poke/rush/dive) e **Reinhardt** (40; os guias também a comparam com ele) —,
   arredondada em direção ao neutro (`|média| ≤ 0.5 → 0`). `Y(D.Mon, a)` usa as
   linhas desses tanques e `Y(a, D.Mon)` as colunas, então as assimetrias da
   planilha se repetem (ex.: `Y(Cassidy, D.Mon) = +2`, `Y(D.Mon, Cassidy) = 0`).
3. Diagonal −11.

> **Descartado como evidência**: os "melhores parceiros por win rate combinado"
> (Torbjörn, Vendetta, Zenyatta, Mei, Symmetra). As mesmas listas do Reinhardt e da
> Junker Queen trazem os mesmos nomes — o número mede o win rate do parceiro, que
> já entra pelo MetaStrength, e não a sinergia com a D.Mon.

As duas células da linha da D.Mon que já estavam preenchidas e discordavam da
pesquisa mudaram: `C(D.Mon, Bastion)` 0 → −1 e `C(D.Mon, Illari)` 0 → −2. Os
números e scripts da coleta não ficam no repositório (como nas outras alterações
de dados em lote); os valores finais são conferidos em `tests/test_dmon.py`.

#### Revisão pós-Season 5 (v1.2.18)

A tabela acima foi montada com os dados de meados de outubro. Desde então a D.Mon
levou dois nerfs (17/09 e 13/10: *Propulsors* gastam mais combustível,
*Fusion Repeater* mais fraco, armadura 275 → 250). A revisão refez o processo com
a mesma calibração:

- **Counters**: rating recoletado no counterwatch.gg (5v5, todas as ranks,
  96.379 partidas, 13/11/2026) e a regra de ajuste da
  [Tabela do Doctrine e da Sombra](#tabela-do-doctrine-e-da-sombra-pesquisa-v1218)
  (±1 só com ≥ 2 fontes independentes contra o rating). Fontes de desempate: os
  vídeos do Awkward ("A Complete D.Mon Guide", 13/08) e do Ants ("The BEST
  D.mon Guide", 24/08), a SenseOS (18/10) e a allthings.how (12/08). Os vídeos e
  a allthings.how são do kit de lançamento.
- **Sinergias**: dado de dupla atualizado (página da D.Mon e páginas dos
  parceiros em que ela aparece no top-3 de tanks) e guias acessíveis hoje
  (allthings.how, elevateboost, gamer.org, vídeo do Awkward). Parte da evidência
  da v1.2.16 veio de sites que hoje bloqueiam o acesso (mobalytics, esports.gg,
  playerauctions); por isso a evidência nova só **troca** um valor quando o
  contradiz (sinal oposto) ou o **reforça** (≥ 3 pontos sobre um +1). O fallback
  recalculado bate com a planilha.

| Célula | Rating | Antes → depois | Motivo |
|---|---|---|---|
| `C(Illari, D.Mon)` | −3.4 | **+2 → −1** | o rating virou (era +23.2) |
| `C(Torbjörn, D.Mon)` | +5.7 | +2 → +1 | o rating caiu (era +24.2) |
| `C(D.Va, D.Mon)` | −6.6 | +1 → −1 | rating |
| `C(Junkrat, D.Mon)` | +3.0 | 0 → +1 | rating, exatamente no limiar |
| `C(Sombra, D.Mon)` | +0.9 | −1 → 0 | rating (as duas páginas dão ±0.9) |
| `C(Genji, D.Mon)` | −2.6 | −1 → **+1** | ajuste: Awkward ("sofre com mobilidade vertical: Genji, Cat, Ball") + SenseOS (flankers) |
| `C(Echo, D.Mon)` | −1.4 | 0 → +1 | ajuste: allthings.how + SenseOS (quem voa) |
| `C(Wrecking Ball, D.Mon)` | −3.4 | −1 → 0 | ajuste: Awkward + allthings.how |
| `Y(D.Mon, Pharah)` / `Y(Pharah, D.Mon)` | — | −1 → **+1** | dado de dupla nas duas páginas (+1.1%) pesa mais que o "evite poke" do elevateboost |
| `Y(D.Mon, Genji)` / `Y(Genji, D.Mon)` | — | +1 → +2 | dado de dupla + allthings.how |
| `Y(D.Mon, Baptiste)` / `Y(Baptiste, D.Mon)` | — | 0 → +1 | dado de dupla |

Os counters mudaram nos dois sentidos (16 células) e as sinergias em 6 células.

> **Descartado**: os counters do elevateboost (citam o próprio counterwatch, não
> são fonte independente), o "win rate combinado" do counterwatch e os sites que
> não abrem (bo3.gg vazio, dotesports e playerauctions bloqueados).
> **Menor confiança**: a virada da Illari (+2 → −1, conferir), os ajustes de Genji
> e Wrecking Ball (vídeo do kit de lançamento) e o Junkrat no limiar.

### Tabela do Doctrine e da Sombra (pesquisa, v1.2.18)

O Doctrine (novo) e a Sombra (rework para Suporte) chegaram na v1.2.16 com as
matrizes quase vazias. Uma pesquisa feita depois do lançamento da Season 5
(6/10/2026) preencheu, com a metodologia da [Tabela da D.Mon](#tabela-da-dmon-pesquisa-v1216):

| Matriz | Doctrine | Sombra |
|---|---|---|
| Counters (`heroes enemy.xlsx`) | linha e coluna, contra os outros 53 | linha e coluna, contra os outros 53 |
| Sinergias (`heroes ally.xlsx`) | fora da pesquisa (ver abaixo) | linha e coluna, **só contra DPS e Tanks** |

O bloco SUP × SUP segue as [Categorias de Suporte](#categorias-de-suporte-sinergias-sup--sup)
(inclusive Mercy × Sombra), e os cruzamentos com a D.Mon ficaram como a pesquisa
dela os deixou (a [revisão da D.Mon](#revisão-pós-season-5-v1218) depois mudou
`C(Sombra, D.Mon)` para 0). As diagonais de counters dos dois continuam
**vazias** (o espelho vale 0 do mesmo jeito).

As **sinergias do Doctrine com DPS e Tanks** foram preenchidas à mão pelo autor,
depois da pesquisa e sem passar por ela: valor igual nos dois sentidos, **+2** com
Anran, Vendetta, Mauga e Ramattra (que mais aproveitam a velocidade de ataque dos
drones), **+1** com Ashe, Bastion, Cassidy, Emre, Genji, Hazard, Orisa, Reaper,
Reinhardt, Sierra, Sojourn, Soldier: 76, Winston e Zarya, e 0 com os demais.

**Kit relevante** (Season 5):

- **Doctrine** — 250 HP, subrole *Survivor* (regen ao usar a mobilidade). Cetro
  hitscan de médio alcance que cura ou causa dano (60, com crítico 1,5×). *Infuse*
  (2 cargas) amplia a próxima ação: o tiro perfura, cura 120 e não tem crítico;
  *Shrouded Momentum* vira voo livre. O *Shrouded Momentum* é a **única
  mobilidade** (cooldown 8 s, −40% de dano, **sem** imunidade a crítico desde o
  lançamento). Os drones dão +30% de velocidade de ataque e cura. O ult
  (*Deliverance*) corta até 50% da vida máxima dos inimigos e é **apagado pelo EMP
  da Sombra**; o Suzu da Kiriko e a bolha da Zarya limpam o debuff. Perfil do
  counterwatch: **Poke 70%** / Rush 50% / Dive 50%.
- **Sombra Suporte** — 225 HP, subrole *Tactician*. Não hackeia mais inimigos:
  *Hot Fix* (2 cargas) cura um aliado à distância e fica nele por até 12 s, curando
  quando ele toma dano. *Cyberspace* é uma zona que cura aliados, causa dano e
  aplica *Weaken* (−50% de dano e cura dos inimigos). O *Translocator* é a fuga
  (alcance menor, 7,5 s, invisibilidade só após 0,75 s). O EMP ficou mais caro.
  Perfil: Poke 10% / Rush 40% / **Dive 100%**.

**Counters** (`heroes enemy.xlsx`):

- Fonte principal: o *counter rating* do counterwatch.gg (5v5, todas as ranks,
  coletado em 13/11/2026) contra o **Doctrine** (206.303 partidas) e contra a
  **Sombra** (150.601). O par Doctrine × Sombra aparece nas duas páginas com o
  mesmo valor e sinal oposto (+4.5 / −4.5).
- Conversão: os limiares calibrados na D.Mon (`|rating| < 3.0 → 0`,
  `< 11.5 → ±1`, `≥ 11.5 → ±2`). `C(X, h)` recebe o valor e `C(h, X) = −C(X, h)`.
- **Ajuste por guias e vídeos**: um valor se move **±1** só quando **≥ 2 fontes
  independentes** concordam contra o rating (fontes em conflito não movem nada).
  Par **sem rating**: decide a evidência dos guias; sem nenhuma, 0.

| Quem countera o Doctrine (`C(X, Doctrine)`) | Valor |
|---|---|
| Tracer, Vendetta, Genji, Anran, Venture, Winston, Doomfist, D.Va, Lúcio, Kiriko, Juno, Moira, Sombra (EMP apaga o ult), Baptiste, Mercy; por ajuste: Hazard, Cassidy, Widowmaker | **+1** |
| Os outros 23 (inclusive D.Mon; por ajuste, Ashe e Zarya, que eram −1) | 0 |
| Bastion, Domina, Hanzo, Mauga, Mei, Orisa, Ramattra, Reinhardt, Roadhog (−11.4), Sigma, Symmetra, Torbjörn | −1 (o Doctrine leva vantagem) |

Nenhum rating contra o Doctrine chega a ±11.5, então não há ±2. O resumo é:
**dive e flankers** o pegam (o *Shrouded Momentum* é a única fuga), e ele pune
**tanks de brawl e DPS parados**.

| Quem countera a Sombra (`C(X, Sombra)`) | Valor |
|---|---|
| Baptiste, Venture, Tracer, Kiriko, Doomfist, Junkrat, Vendetta, Moira, Pharah, Torbjörn | **+1** |
| Os outros 33 (inclusive Winston, Genji, D.Va, Hazard, Sojourn e D.Mon) | 0 |
| Ana, Ashe, Bastion, Doctrine, Junker Queen, Ramattra, Roadhog, Sigma, Zarya | −1 (a Sombra leva vantagem) |
| Mauga (−11.7) | **−2** |

A Sombra pune **tanks grandes** (Weaken corta o dano deles pela metade) e sofre com
quem a alcança depois do Translocator.

**Ajustes aplicados** (rating → valor final):

| Célula | Rating | Faixa | Final | Fontes contra o rating |
|---|---|---|---|---|
| `C(Hazard, Doctrine)` | −0.9 | 0 | **+1** | vídeo do KarQ ("quem me contesta: Winston, Hazard, Doomfist, Tracer, Genji"); SenseOS |
| `C(Cassidy, Doctrine)` | −1.2 | 0 | **+1** | VOD do Awkward ("perco 1v1 de Cassidy quase sempre"); SenseOS |
| `C(Widowmaker, Doctrine)` | −1.3 | 0 | **+1** | Hardcore Gamer; SenseOS |
| `C(Ashe, Doctrine)` | −5.8 | −1 | **0** | Hardcore Gamer; SenseOS |
| `C(Zarya, Doctrine)` | −9.2 | −1 | **0** | KarQ (a bolha limpa o debuff do ult); Hardcore Gamer (o tiro não atravessa a bolha) |

Doomfist × Doctrine, Reaper × Doctrine e Winston × Sombra tinham fontes dos dois
lados e ficaram com o rating.

**Sinergias da Sombra × DPS/Tank** (`heroes ally.xlsx`) — a regra de pontos da
D.Mon, com o mesmo valor nos dois sentidos:

1. Pontos: dado de dupla do counterwatch ("acima do esperado", ≥ 200 partidas por
   par, na página da Sombra **ou** na do parceiro) vale 2; cada guia ou vídeo
   independente vale 1. Soma ≥ 3 → **+2**; 1–2 → **+1**; evidência negativa → −1
   (nenhuma foi encontrada).
   - **+2**: Tracer, Genji (dupla + games.gg + Samito: "o Hot Fix é insano em
     Genji, em Tracer, em qualquer flanker"), Winston, Doomfist (dupla + games.gg:
     "tanks de dive são parceiros naturais").
   - **+1**: Hazard, Vendetta, Anran, Pharah, Soldier: 76 (dado de dupla);
     Wrecking Ball, Venture (games.gg); Zarya, Hanzo (KarQ: o Weaken corta o
     Transcendence e deixa o combo de grav + dragão matar); D.Mon (mantido da v1.2.16).
2. **Sem evidência**: média do que a planilha dá a **Kiriko, Brigitte e Jetpack
   Cat**, os três suportes de perfil Poke/Rush/Dive mais próximo da Sombra
   (distâncias 80, 50 e 40). Pelo kit, a Kiriko também tem teleporte e cleanse, e
   o Samito compara a Sombra nova à Brigitte ("o melhor pocket do jogo; antes era
   o pack da Brig"). Arredondada em direção ao neutro (`|média| ≤ 0.5 → 0`).
   `Y(Sombra, a)` usa as linhas desses suportes e `Y(a, Sombra)` as colunas, então
   as assimetrias se repetem:

| Sem evidência | `Y(Sombra, a)` | `Y(a, Sombra)` |
|---|---|---|
| Cassidy | 0 | **+2** |
| Ashe, Ramattra | +1 | +1 |
| D.Va, Emre, Reaper, Sigma, Sojourn, Torbjörn | 0 | +1 |
| Domina | −1 | 0 |
| Echo, Mauga, Shion, Widowmaker | 0 | −1 |
| Bastion, Freja, Junker Queen, Junkrat, Mei, Orisa, Reinhardt, Roadhog, Sierra, Symmetra | 0 | 0 |

**Fontes usadas**: counterwatch.gg (counters, perfil e duplas); vídeos do YouTube
posteriores ao lançamento — KarQ (kit do Doctrine e da Sombra, guia prático do
Doctrine), Z3tliX (guia do Doctrine), Awkward (VOD Unranked → GM de Doctrine) e
Samito (guia da Sombra Suporte); guias SenseOS (Doctrine e Sombra), Hardcore Gamer
(Doctrine) e games.gg (Sombra). Os vídeos foram lidos pela legenda automática no
idioma original; os keyframes (OCR) só mostraram gameplay, scoreboard, telas de
kit e patch notes.

> **Descartado como evidência**:
> - vídeos do **trial** do Doctrine (12–14/09, kit anterior aos nerfs do
>   lançamento) e vídeos sem afirmação de matchup;
> - o **GGClan** (pré-lançamento; afirma que a Sombra Suporte ainda hackeia
>   inimigos) e guias da **Sombra DPS** (ex.: PC Gamer de 2017);
> - a **boostingfactory**, que repete o texto da games.gg (contou como uma fonte);
> - do counterwatch: o "win rate combinado" e a tabela bruta de pares (não
>   reproduzem o "acima do esperado" publicado), as páginas **6v6** e os win rates
>   por matchup do blog (mesmo provedor do rating, não é fonte independente).
>
> A SenseOS lista counters por **categoria** (atiradores, flankers, tanks de
> iniciação), com o mesmo molde para os dois heróis. Ela entra em 4 dos 5 ajustes:
> são os valores de **menor confiança** da tabela.

Nenhuma célula já preenchida mudou nesta pesquisa: os cruzamentos com a D.Mon
ficaram como estavam. O de counters D.Mon × Sombra só mudou (−1 → 0) na
[revisão da D.Mon](#revisão-pós-season-5-v1218). Os números e scripts da coleta não
ficam no repositório. Os valores finais são conferidos em `tests/test_doctrine.py`
e `tests/test_sombra.py`.

### Tabela do Hudson (pesquisa, v1.2.19)

O Hudson (DPS, Season 6, lançado em 8/12/2026) entrou com as duas matrizes
preenchidas por pesquisa feita em 12/12/2026, quatro dias depois do lançamento,
com a metodologia da [Tabela da D.Mon](#tabela-da-dmon-pesquisa-v1216) e **sem
passar por cima das categorias**:

| Matriz | O que foi preenchido |
|---|---|
| Counters (`heroes enemy.xlsx`) | linha e coluna, contra os outros 54 (antissimétrico; diagonal 0) |
| Sinergias (`heroes ally.xlsx`) | linha e coluna **só contra Tanks e Suportes**; o bloco DPS × DPS fica **vazio** (a dupla de DPS é a [coluna DUO](#classes-de-dps-e-regras-por-tank-coluna-duo)) e `Y(Mercy, Hudson) = −2` segue a [escala do DPS prioritário](#dps-prioritário-sinergia-mercy--dps) |

**Counters** — fonte principal: o *counter rating* do counterwatch.gg na Season 6
(16.746 partidas do Hudson), convertido pelos limiares calibrados na D.Mon
(`|rating| < 3.0 → 0`, `< 11.5 → ±1`, `≥ 11.5 → ±2`). Guias só moveriam um valor
com ≥ 2 fontes independentes contra o rating: nenhum par chegou lá (Cassidy e
Doomfist, games.gg; Zenyatta, Ana e Widowmaker, dexerto — uma fonte cada), então
nenhum guia moveu um valor. O único ajuste é da **Domina**: rating +2.6 (ela fica
com 65% das kills trocadas; 623 jogadores), abaixo do limiar, mas **+1 por decisão
do autor**.

| Quem countera o Hudson (`C(X, Hudson)`) | Valor |
|---|---|
| Symmetra, Brigitte, Shion, Moira (+6.5 / +6.0 / +4.5 / +4.5), D.Mon, Sombra, Junkrat, Kiriko, Reinhardt (+3.0, no limiar), Domina (+2.6, decisão do autor) | **+1** |
| Os outros 34 (inclusive Anran, Wuyang, Lifeweaver −2.7, Cassidy, Doomfist, Zenyatta, Ana, Widowmaker) | 0 |
| D.Va (−3.1, logo acima do limiar), Zarya, Soldier: 76, Jetpack Cat, Mercy, Mauga, Echo, Hazard, Doctrine (−9.8) | −1 (o Hudson leva vantagem) |
| Wrecking Ball (−16.2) | **−2** |

**Sinergias × Tank/Suporte** — a regra de pontos da D.Mon, mesmo valor nos dois
sentidos: dado de dupla do counterwatch "acima do esperado" (na página do Hudson
ou na do parceiro) vale 2 pontos; cada guia independente vale 1.

- **+1** com dado de dupla: Zarya (+1.6), Winston (+1.3), Sombra (+1.1),
  Reinhardt (+1.0), Ana (+1.0), Lifeweaver (+0.9), Moira (+0.7, na página dela);
- **+1** com um guia só (dexerto — **confiança baixa**): Kiriko, Lúcio;
- **sem evidência**: média do que a planilha dá aos DPS de perfil mais próximo no
  counterwatch (Poke/Rush/Dive com distância L1 ≤ 50: **Venture, Shion, Genji,
  Reaper, Vendetta**), arredondada para o neutro (`|média| ≤ 0.5 → 0`). A linha usa
  as linhas desses DPS e a coluna as colunas, então as assimetrias se repetem:

| Sem evidência | `Y(Hudson, a)` | `Y(a, Hudson)` |
|---|---|---|
| D.Mon, Roadhog, Doctrine | +1 | +1 |
| Baptiste, Jetpack Cat | +1 | 0 |
| D.Va, Sigma, Zenyatta | 0 | +1 |
| Brigitte, Wuyang | 0 | −1 |
| Domina, Doomfist, Hazard, Illari, Junker Queen, Juno, Mauga, Mizuki, Orisa, Ramattra, Wrecking Ball | 0 | 0 |

`Y(Hudson, Mercy) = 0` (a direção inversa segue a média dos vizinhos, +0.4).

**Fontes usadas**: [counterwatch.gg](https://www.counterwatch.gg/) (counters,
duplas e perfil do Hudson, Season 6), games.gg, owherostats e dexerto (guias
posteriores ao lançamento). **Descartados**: Mobalytics e namu.wiki (bloquearam
o acesso, HTTP 403) e o "win rate combinado" do counterwatch (não reproduz o
"acima do esperado" publicado).

> **Valores de menor confiança**: Reinhardt (+3.0, exatamente no limiar), D.Va
> (−3.1), o único ±2 (Wrecking Ball, com 4 dias de dados), Kiriko e Lúcio (um guia
> só) e os pares por média dos vizinhos (ex.: Doctrine × Hudson). Vale recoletar o
> rating quando a Season 6 tiver mais partidas.

Os valores finais são conferidos em `tests/test_hudson.py`.

### Stats de meta (Mestre + GM, estimador bayesiano)

Desde a **v1.2.19** o `data/stats_inputs.csv` publicado é gerado por
`tools/coletar_stats3.py` + `tools/stats_bayes.py`. O formato do CSV não mudou
(`map, map_type, map_slug, hero, role, winrate, pickrate`), e o app o lê como
antes (`load_meta_strength`, opção 4 de download).

**O problema.** A página de rates da Blizzard só mostra dados **desde o início do
patch mais recente** ("All stats are pulled from the start of the most recent
patch"). Até um patch de correção de bugs zera a janela: em 12/12/2026 ela tinha
~1,5 dia (patch de 11/12). Não existe série histórica pública por mapa em
Mestre/GM (a Wayback Machine tem um snapshot por mapa, e o counterwatch tem ~200
partidas do Hudson em Mestre). Em GM, **por mapa**, a amostra de começo de patch é
minúscula: a coleta crua de 12/12 tinha 213 winrates de **0%** e 122 de **100%**,
com desvio-padrão do winrate por role de 28–30 pp. Usado cru, o ruído decide o
MetaStrength.

**O modelo.** O winrate do herói h no mapa m, em Mestre + GM, é

    p(h, m) = W(h) + D(h, m)

- **W(h)** — força geral do herói no alto rank. Fontes, cada uma pesando 1/variância:
  o agregado "todos os mapas" de Mestre e de GM do patch atual (~30× a amostra de um
  mapa); o winrate em **todos os ranks** do patch atual como âncora (variância
  τ_W² = o quanto o alto rank costuma se afastar dele); Mestre/GM de **outras
  regiões** no mesmo patch; e os **patches anteriores**.
- **D(h, m)** — efeito do mapa. Prior: o efeito do mapa em todos os ranks (amostra
  enorme) escalado por β; observações: os dados por mapa de Mestre/GM (atuais e
  das fontes auxiliares).

Todas as variâncias saem dos próprios dados, por máxima verossimilhança:

- **Ruído amostral**: `var = K_tier · q / (s_mapa · pickrate^γ)`, com `q` = p(1−p)
  normalizado. `s_mapa` é a fatia do tempo de jogo do tier naquele mapa, estimada
  pela identidade `pickrate_todos-os-mapas = Σ s · pickrate_mapa` (NNLS — no tier
  All ela fecha com erro de 0,02 pp de pickrate). O número de partidas cresce
  linearmente com `s`; γ < 1 é o achado empírico de que herói de pickrate baixa
  aparece em mais partidas do que o tempo de jogo dele sugere (γ sai de uma grade
  0,5–1,0 por verossimilhança: hoje 0,625, com 0,75 a 2,8 pontos; o z² médio por
  faixa de pickrate fica em 0,86–1,24 no Mestre e 0,68–1,15 no GM, sendo 1 o
  calibrado). Em Mestre e GM as fatias são muito desiguais (em GM: Control
  6,1–8,9%; Havana, Numbani e Circuit Royal 0,6–0,7%). A identidade só fecha com
  **todos** os mapas do filtro: enquanto o Aatlis faltava, a fatia dele era
  absorvida pelos outros.
- **Desvios verdadeiros** (τ_W², τ² do mapa): componentes de variância, com pisos
  `TAU_HEROI_MIN = 0,5 pp` e `TAU_MAPA_MIN = 1,0 pp` (no começo de patch o τ do
  mapa no alto rank não é identificável: a verossimilhança aponta 0).
- **Fontes auxiliares**: cada uma soma ao próprio ruído a sua **deriva**, estimada à
  parte — o quanto aquela fonte se afasta do presente na região-alvo (mudança de
  patch, diferença de meta entre regiões), com piso `DERIVA_MIN = 0,5 pp`. Uma
  região que joga diferente ganha deriva alta e pesa pouco, sem regra manual.
- **Recência**: a variância de um patch anterior ainda é multiplicada por
  `2^(idade / 28 dias)` (meia-vida `--meia-vida`, padrão 28).
- **Robustez**: uma fonte que destoa muito do presente num herói (buff/nerf) perde
  peso **naquele herói** na proporção da discrepância (peso Student-t, ν = 4).

O winrate final é a média posterior (limitado a [1, 99]). A **pickrate** passa pelo
mesmo tratamento: prior = pickrate geral do herói no alto rank × popularidade
relativa do mapa em todos os ranks, encolhimento por máxima verossimilhança e
renormalização para somar 100% por vaga em cada role e mapa (100 / 200 / 200).

**Validação nos dados reais** (coleta de 12/12/2026, Americas):

| Checagem | Resultado |
|---|---|
| Ruído de Mestre × GM (agregado, Americas) | z² médio 0,96: a diferença é só ruído — juntar os dois tiers é legítimo |
| Américas × Europa (Mestre / GM) | z² médio 0,92 / 1,01: hoje a diferença é só ruído (deriva estimada ≤ piso) |
| Américas × Ásia | z² 1,26–1,66, desvio extra 1,2–3,3 pp: a Ásia joga diferente e é rebaixada sozinha |
| β (efeito de mapa de todos os ranks → alto rank) | 1,0–1,2: o efeito de mapa de todos os ranks transfere |
| Pickrate por mapa | desvio próprio do alto rank ≈ 7% relativo (tirá-lo custa 10 pontos de log-verossimilhança); peso mediano do dado por mapa 4,1% |

**Resultado da v1.2.19** (o diagnóstico que o `coletar_stats3` imprime):

| Fonte | Peso médio |
|---|---|
| Nível do herói: todos os ranks (âncora) / Mestre+GM atual / Europa+Ásia / Season 5 | 38,8% / 26,2% / 32,2% / 2,9% |
| Efeito do mapa: todos os ranks (prior) / outras regiões / Season 5 | 97,8% / 1,5% / 0,7% |
| Dado **por mapa** de Mestre+GM do patch atual | 1,8% |

Ruído (γ = 0,625): Mestre K = 16,6, GM K = 35,8 (GM tem ~metade da amostra
relativa do Mestre). Season 5 (51 dias, variância ×3,53): deriva do herói 2,64 pp,
peso 2,9%. Europa: deriva no piso (0,5 pp), peso 27,4% no herói. Ásia: deriva
3,36 pp no herói e 4,57 pp no mapa, peso 4,7%. Incerteza mediana do winrate:
**±1,37 pp**; winrates de 34,5% a 60,9%. O desvio do winrate por role ficou em
3,2–4,3 pp (o tier All cru tem 3,1–4,2), contra 28–30 pp do GM cru e 9–11 pp da
Season 5 crua; o MetaStrength resultante tem correlação 0,86–0,93 (mediana 0,90)
com o de todos os ranks, mapa a mapa (o alto rank reordena parte do ranking).
Exemplos: Hanzo em Circuit Royal (GM cru 0%) → 53,0%; Moira em Circuit Royal (GM
cru 0%) → 50,7%; Widowmaker em Junkertown (GM sem dado; Season 5 67,1%) → 52,6%;
Hanzo no Aatlis (GM cru 26,7%, Mestre 9,9%) → 42,8%.

> **O peso migra sozinho.** No começo de um patch quase tudo vem da âncora de todos
> os ranks e do agregado do alto rank. À medida que a amostra cresce, o ruído
> (`K/s`) cai, e o dado de Mestre/GM — inclusive o **por mapa** — passa a mandar,
> sem mudar nenhum parâmetro. Coletar de novo **no mesmo patch** substitui a coleta
> salva (a janela da Blizzard é cumulativa).

**Como publicar** (autor):

    python tools/coletar_stats3.py            # ~12 min: 3 regiões, ~224 páginas
    # confira o diagnóstico impresso; depois commite data/stats_inputs.csv E data/stats_history/

- O início do patch vem da página de patch notes (âncora `patch-AAAA-MM-DD`);
  `--inicio-patch AAAA-MM-DD` força a data.
- Se a região-alvo vier incompleta (rede, layout), **nada** é gravado (código 1); uma
  região auxiliar ruim é só descartada. Página idêntica ao agregado (slug que a
  Blizzard não reconhece) é descartada com aviso, e mapas do filtro da Blizzard que
  o projeto não tem são listados — foi assim que o **Aatlis** apareceu (adicionado
  na v1.2.19; hoje a lista vem vazia).
- `--sem-coleta` reestima a partir de `data/stats_history/` sem rede (resultado
  idêntico byte a byte).
- `data/stats_history/` **não** entra no executável. A coleta da Season 5
  (`2026-10-13_Americas.json`) foi reconstruída do CSV da v1.2.18 (só GM; o início
  do patch é aproximado; as linhas do Grímsvötn daquele CSV eram o agregado, então
  viraram o "todos os mapas" dela). Ela não tem o Aatlis: mapa ausente numa fonte
  antiga só não contribui (fica NaN). Nas coletas de 11/12 a página do Aatlis foi
  baixada à parte no mesmo dia (campo `nota` do JSON).

Testes: `tests/test_stats_bayes.py` (mundo sintético gerado pelo próprio modelo:
encolhimento erra ~4× menos que o GM cru, recupera K, recência, região, robustez,
pickrate somando 100% por vaga) e `tests/test_coletar_stats3.py` (servidor falso
da Blizzard, sem rede: patch notes, descarte de páginas ruins, histórico, pipeline
completo, e os invariantes do CSV e do histórico publicados).

### Mapas Suportados (31 total)

| Modo | Mapas |
|---|---|
| **Control** (7) | Antarctic Peninsula, Busan, Ilios, Lijiang Tower, Nepal, Oasis, Samoa |
| **Escort** (9) | Circuit Royal, Dorado, Havana, Junkertown, Rialto, Route 66, Shambali Monastery, Watchpoint: Gibraltar, Watchpoint: Grímsvötn |
| **Hybrid** (8) | Blizzard World, Eichenwalde, Hollywood, King's Row, Midtown, Neon Junction, Numbani, Paraíso |
| **Push** (4) | Colosseo, Esperança, New Queen Street, Runasapi |
| **Flashpoint** (3) | Aatlis, New Junk City, Suravasa |

**Adicionar um mapa** (como o Aatlis na v1.2.19): uma tupla
`(nome canônico, slug da Blizzard, modo)` em `MAPS_DATA`. Um alias em `MAP_ALIASES`
só é necessário se o nome mudar no idioma do jogo (o Aatlis tem o mesmo nome em
PT-BR). Se o slug do site for diferente do slug do projeto, ele vai em
`BLIZZARD_SLUGS` do `coletar_stats2`, porque um slug desconhecido cai em silêncio
no agregado. Depois disso, regenere o `stats_inputs.csv` pelo `coletar_stats3`.
Um mapa sem linhas no CSV recebe MetaStrength neutro. Isso inclui o override de
stats em `%APPDATA%` de quem baixou pela opção 4 antes do mapa existir: ele só
se corrige ao usar a opção 4 de novo.

### Templates de Imagem

Os templates do **lineup** estão organizados em `assets/heroes/{resolucao}/{role}/` onde `resolucao` é `720p` ou `2k`. Cada arquivo é uma imagem `.png` do retrato ilustrado do herói extraída da tela de seleção do Overwatch 2.

Convenções do banco de lineup (conferidas pelos testes):

- **Dois arquivos por herói** — `<Nome>.png` e `<Nome>.jpg`, dois recortes
  distintos do mesmo retrato. Ambos são **dados PNG** (a extensão `.jpg` é
  histórica) e ambos entram no banco como templates independentes do mesmo
  herói, porque o nome vem do `stem` do arquivo.
- **Nome do arquivo sem pontuação** (`DVa`, `DMon`, `Soldier 76`) — a
  `normalize_hero_name` resolve para a mesma chave do nome canônico.
- **Canal RGB, sem alfa.** O tamanho em pixels não precisa ser exato: o banco 2K
  é quase todo **84×80** (Shion, Sierra e Hudson têm 86×86 e o Doctrine 82×84 e
  87×88, recortes nativos) e o 720p tem entre 41×41 e 86×86, porque
  `load_all_templates` redimensiona **todo** template para o tamanho da
  resolução atual na carga. O que precisa bater é o **enquadramento**.
- **Sem captura 2K do herói?** Derive o template 2K do 720p por reamostragem
  **LANCZOS para 84×80 RGB** (foi assim que a D.Mon entrou no banco 2K na
  v1.2.14). Como o matching normaliza o tamanho na carga, o banco 2K é uma
  fonte de mais qualidade, não uma geometria diferente: medido nas fixtures, a
  reconstrução por LANCZOS dos Tanks já existentes mantém correlação mediana de
  0.75 com o template 2K real e continua elegendo o herói correto na captura 2K.
- **Só tem recorte no tamanho 2K?** (caso do Doctrine na v1.2.16.) No banco 2K
  use o recorte nativo; no 720p, **reduza com LANCZOS para 41×41 RGB** em vez de
  copiar o arquivo 2K. Medido em 102 heróis com retrato real nos dois bancos,
  após a mesma transformação de carga do matching: o 2K reduzido com LANCZOS
  correlaciona 0.765 (CCOEFF médio) com o 720p real, contra 0.696 do 2K usado
  direto — melhor em 98% dos pares. (Shion e Sierra ainda usam a cópia 2K no
  banco 720p.)
- **Só tem o herói em vídeo?** (caso do Hudson na v1.2.19, que entrou com a
  Season 6 antes de existir print.) Tire o recorte 2K de um replay do OBS em
  2560×1440: a **mediana pixel a pixel** de ~90 frames da tela de seleção, com o
  herói parado no slot, apaga o ruído de compressão do vídeo. Um recorte do slot
  aliado (fundo azul, `.png`) e um do inimigo (fundo vermelho, `.jpg`); o 720p sai
  do 2K por LANCZOS para 41×41, como no Doctrine.
- **Um herói por role.** O matching compara cada slot só com a pasta da role do
  slot (`FILE_TO_CATEGORY`), então o template precisa estar na pasta da role
  **atual** do herói.

A pasta `assets/heroes/oculto/` guarda a **silhueta "?"** (mediana de 30 recortes de um
replay 6v6 em 2K). Não é um herói: entra no matching só para rejeitar slots ainda não
revelados.

Os templates dos **bans** ficam em `assets/heroes/bans/` (pasta plana, sem divisão por role ou resolução): um `.png` de 128×128 por herói com o **ícone 3D oficial** — a mesma arte exibida nos slots de ban da UI, que é diferente do retrato ilustrado do lineup. Os nomes de arquivo seguem a mesma convenção dos bancos existentes (`DVa.png`, `Soldier 76.png`, `Lúcio.png`, ...).

**Como gerar um ícone de ban**: baixe o retrato oficial do herói (campo
`portrait` de `https://overfast-api.tekrop.fr/heroes`, PNG 256×256 com alfa,
servido pela CDN da Blizzard), componha sobre um fundo sólido **(40, 40, 40)** e
reduza com **LANCZOS para 128×128**, gravando em RGB. Regerando 7 ícones
existentes por esse caminho a diferença foi **zero** pixel a pixel — é o mesmo
processo dos 52 originais. Foi assim que a D.Mon e o Doctrine ganharam o ícone na
v1.2.16, e o Hudson na v1.2.19 (antes, regerar Doctrine, Hazard e Sombra pelo
mesmo caminho deu diferença zero de novo).

> O ícone de ban **não pode ser derivado do retrato do lineup** — é outra arte.
> Enquanto ele não existir para um herói, `match_bans` apenas nunca o aponta como
> banido (ele não é removido do ranking se for banido) e o validador reporta a
> ausência. A D.Mon ficou nessa situação entre a v1.2.14 e a v1.2.15; desde a
> v1.2.16 todos os heróis têm ícone (55 na v1.2.19).

---

## Dependências

A fonte de verdade das dependências é o **`pyproject.toml`** (lockfile `uv.lock`,
gerenciado pelo `uv`), com grupos separados: **runtime**, **dev** (Ruff, Pyright,
pytest, openpyxl para o conversor), **build** (PyInstaller), **scraper**
(Playwright) e **ocr-win** (winsdk, opcional). O `requirements.txt` é mantido
apenas como referência de transição.

### Dependências de runtime

| Biblioteca | Versão mínima | Finalidade |
|---|---|---|
| `mss` | 10.2.0 | Captura de tela de alta performance |
| `Pillow` | 12.2.0 | Manipulação de imagens, crop, autocontraste |
| `opencv-python` | 4.13.0 | `cv2.matchTemplate` (TM_CCOEFF_NORMED) e redimensionamento |
| `numpy` | 2.4.0 | Arrays numéricos do matching |
| `pandas` | 2.0.0 | Leitura dos CSVs (matrizes e `stats_inputs.csv`) |
| `keyboard` | 0.13.5 | Hotkey global fora do foco da janela (apenas detecção) |
| `rapidfuzz` | 3.14.5 | Fuzzy matching do mapa (OCR) e da busca de heróis por nome |
| `unidecode` | 1.4.0 | Normalização de strings com acentos |
| `pytesseract` | 0.3.13 | Wrapper Python para o Tesseract OCR embutido |
| `rich` | 13.0 | Console rico: tabela de ranking, painel de ameaças, spinner |

### Dependências de desenvolvimento/build (grupos do `pyproject.toml`)

| Biblioteca | Grupo | Finalidade |
|---|---|---|
| `ruff`, `pyright`, `pytest` | dev | Lint/format, type checking e testes |
| `openpyxl` | dev | `tools/xlsx_to_csv.py` (conversão das matrizes de edição) |
| `PyInstaller` | build | Geração do executável `.exe` |
| `playwright` | scraper | `tools/coletar_stats.py` (+ `playwright install chromium`) |
| `winsdk` | ocr-win (opcional) | Backend experimental `Windows.Media.Ocr` |
| `PyAutoGUI` | dev | Seletor visual de coordenadas (`tools/resolucao.py`) |

### Dependências de Stdlib

| Biblioteca | Finalidade |
|---|---|
| `msvcrt` | Leitura de tecla sem echo (`ui/roles.py`, Windows only) |
| `ctypes` | Localização da janela do jogo (user32), identidade na taskbar e, em `infra/perf.py`, prioridade do processo (`SetPriorityClass`) + memória residente (psapi) |
| `tkinter` | Interface gráfica do seletor de área (`tools/resolucao.py`) |
| `unicodedata` | Remoção de acentos para normalização |
| `urllib` | Download de `version.json` e do pacote de update |
| `zipfile`, `shutil`, `subprocess` | Extração e aplicação do pacote de atualização |
| `logging`, `functools`, `threading`, `concurrent.futures` | Log rotativo, caches (`lru_cache`), hotkey/menu em threads e paralelismo do pipeline |

### Dependência Externa (Binária)

| Componente | Localização | Finalidade |
|---|---|---|
| **Tesseract OCR** | `assets/ocr/tesseract.exe` + `assets/ocr/tessdata/` | Reconhecimento óptico de caracteres para identificação do mapa |

O Tesseract está embutido no repositório e no executável. Não é necessário instalá-lo separadamente.

---

## Consumo de recursos (o jogo tem prioridade)

O OWPick roda **ao lado** do Overwatch, muitas vezes em notebook fraco. A regra
de projeto é simples: **quem precisa dos recursos é o jogo**. O pipeline do
TAB+1 é uma ação manual de ~1–2 s, então trocar um pouco da latência dele por
menos contenção de CPU/GPU é sempre um bom negócio.

Os ajustes vivem em `infra/perf.py` e são aplicados no boot por
`perf.tune_runtime()` (passo 4 de [Como o Sistema Inicia](#como-o-sistema-inicia)):

| Ajuste | Efeito | Override |
|---|---|---|
| `BELOW_NORMAL_PRIORITY_CLASS` | Em disputa por CPU, o Windows serve o Overwatch antes do OWPick. Não limita o OWPick quando há núcleo livre | `low_priority: false` |
| `cv2.setNumThreads(1)` | O OpenCV deixa de espalhar o matching por **todos** os núcleos no instante do TAB+1 | `opencv_threads` (`0` = padrão do OpenCV) |
| `cv2.ocl.setUseOpenCL(False)` | Impede o despacho automático (T-API) para a **GPU integrada** — a mesma que renderiza o jogo | — |

**Por que 1 thread não deixa o pipeline mais lento**: os recortes comparados são
minúsculos (~42×57 px em 720p, ~84×114 em 2K) e há ~960 chamadas curtas a
`cv2.matchTemplate` por captura. Nesse tamanho o paralelismo interno do OpenCV
custa quase tanto em sincronização quanto economiza em cálculo — não há ganho
real a perder ao desligá-lo.

Medição do matching (lineup + bans) nas fixtures, em rodadas repetidas na mesma
máquina de 8 núcleos: **a diferença fica dentro do ruído de execução (~±10%)** —
720p ~95–110 ms, 1080p ~150–180 ms, 2K ~260–290 ms nas **duas** configurações.
Ou seja, o custo do ajuste em latência é nulo na prática, e o ganho é o
Overwatch ficar com 7 núcleos e a GPU integrada livres no instante do TAB+1.

O resultado do matching é **idêntico** nas duas configurações (mesmos heróis,
bans, mapa e scores até a 8ª casa decimal) — muda só *quem* executa o cálculo.
O paralelismo que importa continua existindo: o OCR do mapa roda em paralelo ao
matching (`ThreadPoolExecutor(max_workers=2)` no `pipeline.analyze`).

### Instrumentação (`--debug`)

Com `--debug` (ou `settings.debug`), o `owpick.log` registra o tempo de parede de
cada etapa e a memória residente do processo:

```
owpick.perf: etapa captura        123 ms
owpick.perf: etapa ocr-role       174 ms
owpick.perf: etapa recorte          1 ms
owpick.perf: etapa matching       173 ms
owpick.perf: etapa ocr-mapa       192 ms
owpick.perf: etapa ranking          8 ms
owpick.pipeline: memória do processo: 148 MB
```

Fora do modo debug o custo é **zero**: `perf.stage(nome, enabled=False)` não
consulta nem o relógio. Não há dependência nova — só `time.perf_counter()` e
`ctypes`.

---

## Postura de Anticheat / Termos de Serviço (restrição de arquitetura)

Esta é uma **regra permanente de arquitetura** do OWPick, não uma decisão de uma
versão específica. Toda evolução do projeto deve respeitá-la:

1. **Apenas captura passiva de tela.** O programa lê a imagem da tela (via `mss`
   ou do retângulo do cliente da janela do jogo, tarefa 4.3) exatamente como um
   software de screenshot/streaming faria. Nada além disso.
2. **Zero interação com o processo do jogo.** Sem injeção de código, sem leitura
   de memória do Overwatch, sem hook de DirectX/Vulkan, sem overlay renderizado
   sobre o jogo. O OWPick nunca abre, lê ou escreve no processo do jogo.
3. **Zero automação de input.** O programa **não** move o mouse, não clica e não
   pressiona teclas dentro do jogo. A dependência `keyboard` é usada **somente**
   para *detectar* a hotkey global de captura (entrada do usuário), nunca para
   *emitir* input no jogo.
4. **Escopo permanece "terminal + screenshot".** **Não há planos de overlay.** O
   OWPick continua sendo um terminal que apenas tira print da tela e mostra o
   resultado em outra janela (o console). Qualquer pedido de overlay/ESP/aim está
   fora do escopo por design.
5. **Aviso ao usuário.** README e instalador deixam claro que ferramentas
   externas de terceiros são uma **área cinzenta dos Termos de Serviço** do jogo
   e que o uso é **por conta e risco do usuário**.

Essas restrições existem para manter o programa do lado seguro de anticheat/ToS:
um observador passivo, indistinguível de um software de captura de tela comum.

---

## Pontos de Atenção

### Pontos que podem confundir

1. **Perspectiva invertida em `tools/enemy_mult.py`**: as variáveis `allies` e `enemies` têm semântica invertida — são do ponto de vista do herói inimigo avaliado, não do jogador. O código está correto, mas pode confundir quem lê pela primeira vez sem contexto.
2. **Limite conhecido — bans fora de 2K**: um dos 5 slots de ban da fixture 1080p marca MAE 0.152 (> `BAN_MATCH_MAX_SCORE = 0.12`, calibrado em 2K) e é descartado. O mesmo ocorre em duas fixtures 720p da v1.2.11: `full2.png` (Wrecking Ball, MAE 0.152) e `full3.png` (Mercy, 0.141), e na `full4.jpeg` da v1.2.12 (Bastion, 0.135) — o herói correto é o topo do ranking, mas fica acima do limiar. Subir o limiar não resolve (um slot vazio em 720p marca 0.173/0.187/0.192). A **mesma** captura da `full4.jpeg` em 1080p (`full2.jpeg`) acerta os 4 bans, o que confirma que a causa é o **tamanho do ícone**, não o formato JPEG. Documentado como `xfail` em `tests/test_matching_golden.py`; requer métrica/critério de margem mais robustos para os bans.
3. **Modo de vídeo do jogo — recomende "tela cheia sem bordas"**: em **tela
   cheia exclusiva**, qualquer ferramenta externa que capture a tela (o OWPick
   incluso — vale para OBS, ShareX, Game Bar etc.) pode causar uma engasgada
   pontual no instante da captura, por causa de como o Windows gerencia a troca
   de superfície nesse modo. **É uma limitação do SO, não do código do OWPick**:
   não há otimização que a corrija, porque a captura passiva de tela é a única
   forma de leitura permitida pela [postura de anticheat](#postura-de-anticheat--termos-de-serviço-restrição-de-arquitetura).
   Jogar em **"Tela cheia sem bordas" / borderless windowed** costuma eliminar
   esse tipo de engasgada. É também o modo em que a captura do retângulo do
   cliente (`find_overwatch_client_rect`) funciona melhor.
4. **`pandas` é o maior item de memória do processo** (~43 MB de RSS e ~525 ms de
   import, medidos): é usado só para ler três CSVs pequenos, mas a dependência é
   **estrutural** — `core.scoring.load_meta_strength` recebe um `DataFrame`
   (`pd.to_numeric`, `.iterrows()`, `pd.notna`) e `core.heroes.build_matrix_dict`
   também. Trocar por `csv` da stdlib mudaria assinaturas do `core` e as fixtures
   dos testes, então **não** é um ajuste pontual: fica registrado como
   oportunidade, a ser feita só com a suíte golden como rede de segurança.
5. **O badge de role e o OCR do nome do jogador** (bugs corrigidos nas v1.2.12,
   v1.2.13 e v1.2.15): a região do nome inclui o **badge de role**, e ele estraga o
   OCR de **três** formas — que exigiram correções diferentes:
   - **Colado ao nome** (720p, `full4.jpeg`): o OCR devolve `"DVS"` por "D.Va".
     Contra o nome canônico **com** o ponto o score caía a 57.1 → a v1.2.12 passou
     a descartar a **pontuação** dos dois lados.
   - **Como token separado** (1080p, `full3.png`): o OCR devolve `"OVA &"` — o "D"
     sai como "O" e o badge vira `"&"`. O token extra infla o comprimento da
     frase e derrubava o score a 50.0 → a v1.2.13 passou a descartar **tokens sem
     alfanumérico**. (O erro de caractere sozinho não seria fatal: `"OVA"` vs
     `"DVA"` dá 66.7.)
   - **Como o pixel mais brilhante do recorte** (2K, `full2.jpg`, jogador de
     **Mei**): aqui o OCR não devolve nada — **string vazia**, nenhum caractere.
     Não é o fuzzy match: medido, o mesmo recorte lê `""` com todos os `psm` de
     linha (3/6/7/11/12), com e sem dicionário (`load_system_dawg=0`), com e sem
     whitelist de caracteres e nos **dois** engines (`--oem 1` e `3`). A causa é a
     **binarização**: o fundo dessa tela é quase preto (88% dos pixels ficam abaixo
     de 38 depois do autocontraste), o autocontraste **global** é puxado pelo badge
     — o ponto mais claro do recorte — e as hastes finas do nome em itálico
     continuam cinza. → a v1.2.15 acrescentou um **segundo pré-processo** (contraste
     **local**, CLAHE + Otsu), tentado só quando o padrão não devolve nome; com ele
     o mesmo recorte lê `"MEI"` e marca **100**. Ver a cascata `_OCR_RECIPES` em
     [`infra/player_hero.py`](#infraplayer_heropy).

   Nos três casos a falha era **silenciosa**: o herói ficava abaixo de
   `MIN_CONFIDENCE = 60`, o pipeline usava a role manual (`Roles.txt`) e o ranking
   saía para a role errada sem nenhum erro visível — com o `Roles.txt` em SUP, era
   exatamente o sintoma relatado de "jogando de Mei, aparecem opções de Suporte".
   Nenhuma das correções é caso especial de um herói — as três valem para qualquer
   nome, e a última ajuda **todo** recorte escuro. Se um bug parecido reaparecer,
   olhe primeiro o **texto cru do OCR** no log de `--debug` (`read_hero_name` loga,
   **por tentativa**, o texto lido, o melhor candidato e o score) antes de
   suspeitar da região ou do formato da imagem: as **três** fixtures da mesma
   partida (720p JPEG, 1080p JPEG, 1080p PNG) leem o mesmo conteúdo e erram de
   formas diferentes, então nem a resolução nem o formato explicam sozinhos.

   **Nomes curtos são o pior caso** dos três modos de falha, e por um motivo
   estrutural: cada caractere ilegível vale muito mais no ratio quando o nome tem
   3–4 letras. É por isso que D.Va e Mei — e não `Wrecking Ball` — foram os heróis
   que expuseram cada bug.

   **Nota de calibração**: os reads degradados ficam em **66.7**, e lixo curto de
   OCR (`"HAND"`, `"VAS"`) também alcança 66.7. Ou seja, `MIN_CONFIDENCE` **não**
   pode subir acima disso sem perder a D.Va. Trocar o limiar por um critério de
   **margem** (1º vs 2º colocado — nesses reads a margem real é de 16 a 30 pontos)
   é o caminho se um dia for preciso apertar a rejeição.

6. **Winrate `0` em `stats_inputs.csv` NÃO é "sem dados"** (v1.2.14): a célula
   **vazia** é que representa ausência — `load_meta_strength` a descarta antes de
   calcular `wr̄_role`/`σ_role`. Um `0` explícito é um valor como outro qualquer:
   ele entra na estatística da role e comprime o z-score de **todos** os heróis
   dela. Foi o caso da D.Mon até a v1.2.16; detalhes e números em
   [Herói sem dados](#herói-sem-dados-linhacoluna-vazia-e-winrate-0). Desde a
   v1.2.19 o CSV publicado vem do estimador (`coletar_stats3`), sem 0 cru nem
   célula vazia.

### Adição de Novos Heróis

A adição é **genérica**: nada no código conhece herói por nome (fora das regras
declaradas da Mercy/Bastion). Tudo deriva de `HEROES_ROLES` + assets + dados.
A ordem abaixo é a que a v1.2.14 (D.Mon) seguiu.

1. **`HEROES_ROLES`** em `src/owpick/core/heroes.py` — fonte de verdade de nome e
   role; mantenha a ordem alfabética da lista. Isso sozinho já propaga para
   favoritos, modo `sim`, OCR do nome do jogador, ranking, validação e a
   **pickrate neutra** da role (que é `slots/|heróis(role)|`, nunca uma constante).
   Confira que `normalize_hero_name` resolve o nome novo para uma chave **única**
   (a regra atual já apaga `: . ' \``: `"D.Va"`→`dva`, `"D.Mon"`→`dmon`).
2. **Templates do lineup** em `assets/heroes/720p/<role>/` e `assets/heroes/2k/<role>/`
   — ver as convenções em [Templates de Imagem](#templates-de-imagem), inclusive
   como derivar o 2K do 720p quando só existe uma captura e como tirar o recorte
   de um replay em vídeo (Hudson, v1.2.19).
3. **Ícone de ban** em `assets/heroes/bans/` (128×128, ícone 3D oficial — ver
   [como gerar](#templates-de-imagem)). É o único item **opcional**: sem ele o
   herói apenas nunca é detectado como banido (o validador avisa). Não improvise a
   partir do retrato do lineup — é outra arte.
4. **Matrizes**: edite `data/heroes ally.xlsx` e `data/heroes enemy.xlsx`
   (linha **e** coluna, na posição alfabética — a ordem das planilhas é a ASCII,
   com maiúsculas antes: `DMon`, `DVa`, `Doctrine`, `Domina`) e rode
   `python tools/xlsx_to_csv.py` para regenerar `data/synergies.csv` /
   `data/counters.csv`, que são o que o runtime lê. Nas **sinergias**, um DPS novo
   **não** recebe valores contra os outros DPS (o bloco DPS × DPS fica vazio — ver
   [Classes de DPS e regras por tank](#classes-de-dps-e-regras-por-tank-coluna-duo)),
   mas recebe um valor em `Y(Mercy, <DPS>)` na escala do
   [DPS prioritário](#dps-prioritário-sinergia-mercy--dps); um Suporte novo, os
   valores da sua [categoria de suporte](#categorias-de-suporte-sinergias-sup--sup).
   Ainda sem opinião formada sobre o herói? Deixe as células **vazias** — é
   ausência de dado, e vale 0 nos dois sentidos (ver
   [Herói sem dados](#herói-sem-dados-linhacoluna-vazia-e-winrate-0)). Para
   preencher a partir de dados externos, veja como a
   [Tabela da D.Mon](#tabela-da-dmon-pesquisa-v1216) calibrou a conversão.
5. **Regras de dupla** (`data/dps_duo_rules.json`, editado à mão): um **DPS** novo
   entra em uma classe de cada eixo (`dano` e `estilo`) e, se for o caso, na
   `flanker`; um **Tank** novo entra em exatamente uma regra (e na lista do trio,
   se fizer sentido). Ver
   [Classes de DPS e regras por tank](#classes-de-dps-e-regras-por-tank-coluna-duo).
   Suporte novo não entra aqui, a menos que vire suporte de um trio.
6. **Stats**: rode `python tools/coletar_stats3.py` para regenerar
   `data/stats_inputs.csv` com o herói novo em todos os mapas e commite junto
   `data/stats_history/` (ver [Stats de meta](#stats-de-meta-mestre--gm-estimador-bayesiano)).
   Herói novo não tem patch anterior: o valor vem do alto rank do patch atual e
   da âncora de todos os ranks, e nenhuma célula sai vazia. Só os scrapers crus
   (`coletar_stats.py`/`coletar_stats2.py`) deixam células **vazias** enquanto o
   site não tem dados — leia o aviso sobre winrate `0` vs vazio em
   [Herói sem dados](#herói-sem-dados-linhacoluna-vazia-e-winrate-0) antes de
   preencher à mão.
7. **Testes**: atualize as contagens oficiais em `tests/test_utils.py`
   (`TestCanonicalData`) e as listas de classes/regras em `tests/test_duo.py`, e
   use `tests/test_hudson.py` (DPS), `tests/test_dmon.py` (Tank) ou
   `tests/test_doctrine.py` (Suporte) como gabarito da aceitação ponta a ponta do
   herói novo. Para fixar valores vindos de pesquisa, `tests/test_sombra.py` é o
   modelo mais curto.

O validador (`infra/validation.py`, roda nos testes e no boot com `--debug`)
aponta exatamente o que estiver faltando em cada um desses pontos.
`tests/test_doctrine.py::test_nenhum_template_com_nome_orfao` pega o erro inverso:
um arquivo cujo nome não resolve para herói nenhum (ex.: `Doctrine.jpg.png`, que
vira a chave `doctrine-jpg`).

### Mudança de role de um herói

Quando o jogo troca a role de um herói (v1.2.16: Sombra, DPS → Suporte), o nome
não muda — então as planilhas não mudam de posição —, mas tudo que é indexado por
role precisa acompanhar:

1. **`HEROES_ROLES`**: tire o herói da lista antiga e ponha na nova, em ordem
   alfabética.
2. **Templates do lineup**: mova `<Nome>.png`/`<Nome>.jpg` para a pasta da nova
   role nos **dois** bancos (`assets/heroes/{720p,2k}/<role>/`). O ícone de ban não
   muda de lugar (a pasta é plana).
3. **Matrizes**: os pares do herói com a role antiga e a nova seguiam regras de
   categoria que não valem mais. Classifique-o na categoria da role nova e
   reavalie/limpe o resto da linha e da coluna. Se ele entrou ou saiu de DPS ou
   Tank, atualize também `data/dps_duo_rules.json` (classes do DPS, regra do
   tank); o validador acusa herói da role errada ali.
4. **Stats**: a coluna `role` do `stats_inputs.csv` decide com quem o herói é
   comparado no MetaStrength. Troque a role nas 30 linhas e mova-as para o bloco
   da role nova (a ordem de `HEROES_ROLES` é a que os scrapers gravam). Se o
   rework mudou o kit, os números antigos descrevem outro herói — deixe vazio até
   a próxima coleta. Com o `coletar_stats3`, a coleta seguinte já sai com a role
   nova; como o histórico de `data/stats_history/` descreve o kit antigo, rode
   essa primeira coleta com `--sem-historico` (o peso robusto já corta a fonte
   discrepante, mas não precisa contar com ele).
5. **Favoritos dos usuários**: nada a fazer. `storage.sync_role_files` roda no
   boot e refaz `DPS/SUP/TANK.txt` a partir do `ALL.txt` com a role atual.
6. **Testes que fixam contagens** (`tests/test_utils.py`) e listas por role nos
   testes sintéticos (ex.: a escala de `Y(Mercy, <DPS>)` em `tests/test_scoring.py`
   e as classes/regras em `tests/test_duo.py`).

Alterações de dados em lote (inserir linha/coluna nas planilhas preservando
estilos e formatação condicional, inserir o herói em todos os mapas do
`stats_inputs.csv`) foram feitas por um **script Python temporário**, executado
uma vez e **removido** depois — o repositório só guarda o resultado e as
ferramentas permanentes de `tools/`.
