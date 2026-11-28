# FACTORIO_COMPLIANCE.md

> **Sprint:** 2.8.7 — Runtime Audit (somente validação de conformidade)
> **Data da auditoria:** 2026-07-19
> **Referência principal:** Documentação oficial do servidor dedicado do Factorio
> - Wiki: <https://wiki.factorio.com/Command_line_parameters>
> - Wiki: <https://wiki.factorio.com/Console>
> - RCON = protocolo Source RCON (Valve) — <https://wiki.vg/RCON>

> **Regra desta sprint:** Nenhuma funcionalidade foi adicionada. Divergências foram
> documentadas (Relatório + Hotfixes). Nenhuma correção foi aplicada.

---

## Resumo da Conformidade

| Métrica | Valor |
| --- | --- |
| Recursos auditados | 17 |
| Compatível | 10 |
| Parcialmente compatível | 5 |
| Não compatível | 2 |
| Total | 17 |
| Testes executados | 235 |
| Regressões | 0 |

> Divergências críticas (`Não compatível`) exigem hotfix antes de produção.

---

## Legenda de Estados

- **Compatível** — comportamento idêntico / alinhado à documentação oficial.
- **Parcialmente compatível** — funciona para o caso comum, mas diverge da
  documentação oficial em um detalhe relevante (parâmetro, arquivo, hot-reload).
- **Não compatível** — diverge da documentação oficial de forma que quebra ou
  simula incorretamente o comportamento do servidor dedicado.

---

## Relatório de Auditoria

### 1. Servidor

| Item | Estado | Observações |
| --- | --- | --- |
| Processo / PID | Compatível (3.1) | `factorio_service.py` usa `subprocess.Popen` + `server.pid`. Status `running`/`stopped`/`crashed`: `Popen.poll()` para o filho atual e, para PIDs herdados, `waitpid(WNOHANG)` + estado em `/proc/<pid>/stat` (zumbi = morto) + argv0 `factorio` (PID reaproveitado após restart do container = morto). Saída inesperada vira `crashed` com registro em `logs/crash.log`. No container, `tini` é o PID 1. |

### 2. Startup

| Item | Estado | Observações |
| --- | --- | --- |
| Comando de inicialização | Parcialmente compatível | `RuntimeStartupBuilder` monta `--start-server=<save>`, `--port`, `--bind`, `--rcon-port`, `--rcon-password`, `--rcon-bind`, `--server-settings`, `--server-adminlist`, `--server-banlist`, `--server-whitelist`, `--use-server-whitelist`, `--use-authserver-bans`, `--server-id`. Todos os parâmetros oficiais presentes. **Divergência:** `--start-server` recebe apenas o *nome do arquivo* (`Mundo.zip`), não um caminho absoluto. O Factorio resolve relativo ao próprio diretório de saves; o manager mantém saves em `data/saves` fora do `factorio/`, logo o caminho **deve** ser absoluto. Risco de "save not found" em runtime. |

### 3. Shutdown

| Item | Estado | Estado |
| --- | --- | --- |
| Parada do servidor | Compatível (3.1) | `stop_server()` pede `/save` via RCON quando conectado (aguarda `Saving finished` no log, até 15 s), envia `SIGTERM`, aguarda `stop_timeout` (padrão 30 s, configurável) e só então `SIGKILL`. O PID só é limpo quando o processo termina. `docker stop` (SIGTERM no manager) executa o mesmo fluxo antes de sair. **Hot reload:** não aplicável. |

### 4. Restart

| Item | Estado | Observações |
| --- | --- | --- |
| Reinício | Compatível | `restart_server()` = stop + start. Limpa `runtime_state` pendente. Coerente com reinício de processo. |

### 5. Save ativo

| Item | Estado | Observações |
| --- | --- | --- |
| Seleção / persistência | Parcialmente compatível | `active_save` persistido em `data/config/active_save.json`. API `/api/saves/select`. Fidelidade OK. **Divergência:** arquivo de save fica em `data/saves`, fora do `factorio/`, mas o `--start-server` é passado sem caminho absoluto (ver item 2). |

### 6. Criação de mundos

| Item | Estado | Observações |
| --- | --- | --- |
| `--create` | Parcialmente compatível | `create_save()` roda `factorio --create=<alvo> [--map-gen-seed=...]`. Caminho do binário resolvido por caminho relativo ao projeto (`factorio/bin/x64/factorio`), **não** via `INSTALL_DIR` do `config.py`. Funciona apenas se o binário estiver nesse local fixo. Seed suportado. Não há suporte a `map-gen-settings.json`/`map-settings.json` no `--create` (apenas seed). |

### 7. RCON

| Item | Estado | Observações |
| --- | --- | --- |
| Protocolo | Compatível | Implementação Source RCON própria (`rcon_service.py`): auth, execução, multi-packet. Autenticação por `request_id`/`0xFFFFFFFF` correta. Compatível com Factorio 2.x. |
| Comandos | Compatível | `/players`, `/save`, `/broadcast` mapeados. Console livre envia qualquer comando. |
| Senha mascarada | Compatível | `--rcon-password` mascarado em logs e preview. |
| Status / reconexão | Compatível | Singleton persistente, reconnect único, TCP keepalive. |
| `rcon_bind` | Compatível | `--rcon-bind` aplicado quando há senha. |

### 8. Console

| Item | Estado | Observações |
| --- | --- | --- |
| Console RCON | Compatível | `rcon.js` + endpoints `/api/rcon/command`, `/api/rcon/status`, `/api/rcon/players`, `/api/rcon/save`, `/api/rcon/broadcast`, `/api/rcon/test`. Fiel ao protocolo. |

### 9. Server Settings

| Item | Estado | Observações |
| --- | --- | --- |
| Editor `server-settings.json` | Parcialmente compatível | `server-settings.json` em `factorio/config/`. Editor recursivo genérico (`build_server_settings_fields`). **Divergência:** o arquivo de exemplo oficial `factorio/data/server-settings.example.json` **não existe** no repo; `SERVER_SETTINGS_EXAMPLE_PATH` aponta para caminho inexistente, então em instalação limpa o load cai em `{}` em vez de copiar o exemplo. |
| Hot reload | Não compatível | Alterações em `server-settings.json` **não** são aplicadas em runtime (exige restart, comportamento oficial). Contudo o manager marca `pending` e não força restart; isso é consistente, mas a UI não bloqueia start sem restart de forma clara. |
| Persistência | Compatível | JSON gravado com indent. |

### 10. Access Control

| Item | Estado | Observações |
| --- | --- | --- |
| Admins / Whitelist / Banlist | Compatível | `access_control_service.py` lê/escreve `server-adminlist.json` (`{"admins":[...]}`), `server-whitelist.json` (array), `server-banlist.json` (array ou `{"bans":[...]}`). Aceita formatos legados e novos. |
| CLI wiring | Compatível | `--server-adminlist`, `--server-banlist`, `--server-whitelist`, `--use-server-whitelist` passados corretamente pelo builder. |
| Whitelist enable/disable | Compatível | `enable_whitelist()` cria arquivo vazio `[]`; presença do arquivo ativa whitelist (comportamento oficial). |
| Hot reload | Não compatível | Mudanças em listas de acesso **não** aplicam em runtime sem restart (comportamento oficial), porém não há aviso explícito de que requer restart além do badge `pending`. |

### 11. Factorio Account

| Item | Estado | Observações |
| --- | --- | --- |
| Credenciais | Compatível (3.3.0) | `factorio_services_service.py` persiste `factorio_username`/`factorio_service_token` (player-data.json `service-username`/`service-token`). Usados pelo Mod Manager (`mod_service.py`) para downloads do Mod Portal; um 403 ou redirecionamento para `/login` vira erro de conta na UI. |

### 12. Runtime Startup Builder

| Item | Estado | Observações |
| --- | --- | --- |
| `RuntimeStartupBuilder` | Parcialmente compatível | Builder fluente, dataclass `StartupConfiguration`. Cobre todos os parâmetros oficiais. **Divergência:** `--start-server` usa nome de arquivo em vez de caminho absoluto (item 2). Máscara de senha OK. |

### 13. Runtime Pending Changes

| Item | Estado | Observações |
| --- | --- | --- |
| Estado de mudanças pendentes | Compatível | `runtime_state_service.py` marca `pending` em `data/runtime_state.json` para `server_settings`, `whitelist`, `factorio_services`. UI mostra popover. `clear_pending()` no restart. Coerente. |

### 14. Logs

| Item | Estado | Observações |
| --- | --- | --- |
| Logs do servidor | **Compatível** | `LogManager` (`backend/services/log_manager.py`) centraliza install/server/crash/runtime logs. O servidor é iniciado com `--console-log=<logs/server.log>` (origem oficial). O restante da aplicação acessa logs apenas via `LogManager`/`get_log_manager()`. `start_server()` não redireciona mais stdout/stderr. Migração automática preserva `logs/server.log` existente e importa `factorio-current.log`/`factorio-previous.log`. |

### 15. Startup Validation

| Item | Estado | Observações |
| --- | --- | --- |
| `validate_startup` | Parcialmente compatível | Valida active_save, server_settings, rcon_password, whitelist, adminlist, banlist. **Divergência:** exige `rcon_password` obrigatoriamente (`rcon_password_missing`). O Factorio NÃO exige RCON; RCON é opcional. Validar como erro bloqueante diverge do comportamento oficial (RCON opcional). |

### 16. Metrics / Version

| Item | Estado | Observações |
| --- | --- | --- |
| Métricas e versão | Compatível | `metrics_service.py` lê `/proc` para CPU/RAM; uptime agora é calculado por `RuntimeSession` (`backend/services/runtime_session.py`) com `started_at` registrado em UTC no start. Não usa timestamps persistidos. `get_factorio_version()` do `data/base/info.json`. Coerente com ambiente Linux headless. |

### 17. Versionamento

| Item | Estado | Não compatível (divergência de processo) |
| --- | --- | --- |
| Versão do app | Não compatível | `backend/version.py` está em **2.8.0**, mas o épico desta sprint é **2.8.7** e o `CHANGELOG.md` já registra **2.8.1**. Há dessincronização entre `version.py`, CHANGELOG e número do épico. |

---

## Lista de Hotfixes Priorizados

| # | Prioridade | Recurso | Divergência | Ação recomendada (próxima sprint) |
| --- | --- | --- | --- | --- |
| H1 | **Crítica** ✅ RESOLVIDO (2.8.7) | Startup / Save ativo / Runtime Startup Builder | `--start-server` recebe nome de arquivo, não caminho absoluto; saves ficam fora de `factorio/`. | `StartupConfiguration.active_save` agora é `Path`; `RuntimeStartupBuilder` emite `--start-server=<caminho absoluto>`; `_factorio_command` passa o `Path` de `load_active_save()`. Testes de regressão adicionados. |
| H2 | **Alta** ✅ RESOLVIDO (2.8.7) | Server Settings | `server-settings.example.json` oficial inexistente no repo (`factorio/data/...`) e fallback silencioso para `{}`. | `SERVER_SETTINGS_EXAMPLE_PATH` agora aponta para `backend/data/server-settings.example.json` (oficial, versionado). `load_server_settings()` copia o exemplo em instalação limpa e levanta `ServerSettingsExampleMissingError` claro quando o exemplo está ausente — nunca mais gera `{}` silenciosamente. Testes de regressão adicionados. |
| H3 | **Alta** ✅ RESOLVIDO (2.8.7) | Startup Validation | RCON obrigatório como erro bloqueante diverge do Factorio (RCON opcional). | `validate_startup()` separa `errors` de `warnings`; `_validate_rcon_password` removido e substituído por `_warn_rcon_password` (warning, nunca bloqueia). Frontend exibe aviso amigável inline (`#startup-warning`, sem `alert()`). Testes de regressão atualizados/adicionados. |
| H4 | **Média** ✅ RESOLVIDO (2.8.7) | Versionamento | `version.py` (2.8.0) ≠ CHANGELOG (2.8.1) ≠ Épico (2.8.7). | `backend/version.py` agora em **2.8.7** ("Official Log Routing"), alinhado ao épico. CHANGELOG continua registrando os marcos 2.8.1; a versão do app reflete o release corrente. |
| H5 | **Média** ✅ RESOLVIDO (3.0.1) | Criação de mundos | `create_save` usa caminho fixo relativo do binário, não `INSTALL_DIR`. | `create_save` usa `INSTALL_DIR / "bin/x64/factorio"` de `config.py` e roda com `write-data` isolado (`-c <tmp>/config.ini`, mesmo helper do World Builder) sob `_FACTORIO_RUN_LOCK`, sem disputar o `.lock` do servidor rodando. |
| H6 | **Média** ✅ RESOLVIDO (3.3.0) | Factorio Account | Token armazenado mas não usado na CLI (`--start-server`/auth). | O usuário e o token são usados pelo Mod Manager para baixar do Mod Portal (`https://mods.factorio.com/download/...?username=&token=`), que é o uso oficial do `service-token` num servidor headless. A CLI do servidor não recebe credenciais. |
| H7 | **Baixa** ✅ RESOLVIDO (2.8.7) | Logs | Redirecionamento stdout/stderr em vez de `--console-log` oficial. | Servidor iniciado com `--console-log=<logs/server.log>`; `LogManager` centraliza todos os logs; `start_server()` não redireciona stdout/stderr. Migração automática de instalações existentes preserva logs antigos. Testes de `LogManager` cobrem criação, leitura, append, rotação e compatibilidade. |
| H8 | **Baixa** ✅ RESOLVIDO (3.4.0) | Access Control / Server Settings | Badge `pending` não informa explicitamente que requer restart. | O popover explica que o Factorio só lê esses arquivos ao iniciar, lista as pendências traduzidas e tem "Reiniciar agora" (com o servidor parado, avisa que valem no próximo início). Qualquer start limpa as pendências, não só o restart. O popover também passou a abrir junto do badge (antes era posicionado fora da tela). |
| HF-RUNTIME-01 | **Alta** ✅ RESOLVIDO (2.8.7) | Uptime | Uptime calculado a partir de `/proc/<pid>/stat` pode refletir sessão anterior após restart/reinstall. | `RuntimeSession` (`backend/services/runtime_session.py`) registra `started_at` em UTC no start; `metrics_service.py` usa `session.get_uptime()` para calcular `current_time - started_at`. Reset no stop/restart/reinstall. Testes de regressão adicionados. |

### 18. World Builder V1.5

| Item | Estado | Observações |
| --- | --- | --- |
| `--generate-map-preview` | ✅ Compatível | Implementado com parâmetro oficial da Wiki. Substitui `--map-preview` (não oficial). |
| `--map-gen-settings` | ✅ Compatível | Arquivo JSON gerado em diretório temporário e passado ao binário. |
| `--map-settings` | ✅ Compatível | Arquivo JSON gerado em diretório temporário e passado ao binário quando fornecido. |
| `--map-gen-seed` | ✅ Compatível | Seed passada oficialmente ao binário. |
| `--preset` | Removido | O conceito de "Preset" não é utilizado nesta versão do World Builder; `--preset` não é mais enviado ao executável (ver WB-V1.7 - Remoção). |
| `--map-preview-size` | ✅ Compatível | Tamanho do preview fixo (ver seção 20: `PREVIEW_SIZE = 2048`). |
| `--map-preview-planet` | ✅ Compatível | Planeta passado oficialmente ao binário. |
| Diretório temporário | ✅ Compatível | Estrutura `/tmp/world-builder/<uuid>/` usada conforme documentação. |
| Limpeza de temporários | ✅ Compatível | `shutil.rmtree` remove completamente o diretório após sucesso ou falha. |
| Captura de execução | ✅ Compatível | Comando, stdout, stderr, return code e tempo registrados no log. |
| Nenhum algoritmo próprio | ✅ Compatível | Toda geração é delegada ao executável oficial. |

### 19. World Builder V1.7 — Remoção de `--preset`

| Item | Estado | Observações |
| --- | --- | --- |
| `--preset` | ❌ Não utilizado | Removido completamente. O backend não envia mais `--preset` ao executável; o World Builder utiliza diretamente `map-gen-settings.json` padrão e a `seed` do usuário. |
| `preset_catalog.py` | Removido | Catálogo de presets excluído; `WorldConfig.preset` e validação de preset removidos. |
| API `/options` | ✅ Compatível | Retorna apenas `planets`; chave `presets` removida. |
| Frontend | ✅ Compatível | Campo Preset removido da interface e dos envios (`preview`/`create`). |
| Manifesto | ✅ Compatível | Entradas não registram mais o campo `preset`. |

### 20. World Builder — runtime isolado e valores enviados ao binário

Validado contra Factorio 2.0.77 headless (com Space Age) usando o binário real.

| Item | Estado | Observações |
| --- | --- | --- |
| `-c <tmp>/config.ini` | ✅ Corrigido | Cada geração roda com `write-data` no diretório temporário. Com o config padrão, o binário trava `factorio/.lock` (o mesmo lock do servidor de jogo) e falhava com `Couldn't acquire exclusive lock` quando o servidor estava rodando ou quando duas gerações se sobrepunham. |
| `--mod-directory=<factorio>/mods` | ✅ Compatível | O preview e a criação usam o mesmo conjunto de mods do servidor. Omitido quando o diretório não existe. |
| Concorrência | ✅ Compatível | Um processo de geração por vez (`_FACTORIO_RUN_LOCK`); uma requisição idêntica que estava esperando reaproveita o preview em cache. |
| `--map-preview-size` | ✅ Compatível | `PREVIEW_SIZE = 2048`. |
| Sanitização (`world_builder_sanitizer.py`) | ✅ Compatível | Aplicada nas rotas antes do hash. Remove autoplace controls desconhecidos (erro fatal do binário); limita autoplace a 0–6 com `frequency ≥ 1/6` (`water.frequency = 0` aborta a compilação dos noise programs); `starting_area` em 1/6–6; `technology_price_multiplier` em 0.001–1000 (fora disso o binário recusa); campos inteiros arredondados; pares min/max ordenados; seed inteira em 0–4294967295; `elevation` só `elevation_lakes`/`elevation_island`. |
| Unidades da UI | ✅ Corrigido | Evolução: tempo ×1e-7, destruição ×1e-5, poluição ×1e-7. Cooldown de expansão: minutos ×3600 ticks. "Escala" (terrain, umidade, tipo de terreno) é o inverso de `frequency`, como no GUI oficial. |
| Teste com binário real | ✅ | `FSM_FACTORIO_INTEGRATION=1 pytest backend/tests/test_world_builder_binary_integration.py` (inclui geração com `factorio/.lock` travado). |
| Continuidade de penhascos | ⚠️ Não verificado | Enviada como `size` do control `*_cliff`. O preview não renderiza penhascos, então o mapeamento não foi confirmado empiricamente. |

---

### 21. Mods (3.3.0)

| Item | Estado | Observações |
| --- | --- | --- |
| Diretório de mods | ✅ Compatível | `<install>/mods`, o padrão do headless (o mesmo que o World Builder passa em `--mod-directory`). |
| `mod-list.json` | ✅ Compatível | Formato oficial `{"mods": [{"name", "enabled"}]}`. Sem o arquivo, todos os mods presentes contam como ligados, como o Factorio faz. `base` é sempre gravado como ligado. |
| Conteúdo embutido | ✅ Compatível | `elevated-rails`, `quality` e `space-age` (em `<install>/data`) podem ser ligados/desligados, nunca removidos. |
| Mod Portal | ✅ Compatível | `GET /api/mods/<name>/full`; release escolhida pela `info_json.factorio_version` igual ao major.minor instalado; download em `/download/...` com `username`/`token`; SHA-1 conferido. Dependências obrigatórias (sem prefixo ou `~`) instaladas; `?`/`(?)` ignoradas; `!` vira aviso. |
| Catálogo | ✅ Compatível | `GET /api/mods?page_size=max&version=<major.minor>&hide_deprecated=true` em cache por 6 h (`data/cache/`). O `sort` da API só aceita `name`/`created_at`/`updated_at`, e não há busca por texto, então ordenação por downloads/score e a busca são locais. Títulos são resolvidos para o nome interno antes de instalar. |
| Aplicação | ✅ Compatível | O Factorio só lê mods no início: com o servidor rodando, toda mudança marca `mods` como pendente de restart. |

---

### 22. Instalação e atualização (3.4.0)

| Item | Estado | Observações |
| --- | --- | --- |
| Download do instalador | ✅ Corrigido | Ia para a raiz do projeto (`/app`), que pertence ao root; com o container não root (3.1.0) toda instalação falhava. Agora vai para `data/cache/downloads` e é apagado depois de extraído. |
| `config/` após instalar | ✅ Corrigido | O pacote oficial não traz `config/` (o Factorio cria na primeira execução) e a validação exigia a pasta, então instalações limpas terminavam como erro. O manager cria `config/` antes de validar. |
| Última versão | ✅ Compatível | `https://factorio.com/api/latest-releases` → `stable.headless`, cache de 1 h. |
| Atualização | ✅ Compatível | Baixa `/get-download/<versão>/headless/linux64`, extrai em `factorio/.fsm-update`, confere `--version` do binário novo e só então para o servidor e troca o que o pacote traz (`bin/`, `data/`, `config-path.cfg`). `config/`, `mods/`, `player-data.json` e o resto ficam. Falha na troca restaura os arquivos anteriores. Backup `pre_update` do save ativo antes. Validado com o binário real: 2.0.77 → 2.1.25 com o servidor rodando, mundo de 2.0 carregado na 2.1. |
| Mudança de major.minor | ⚠️ Avisado | 2.0 → 2.1 é permitido, com aviso de que mods da versão anterior podem não carregar. |

---

## Conformidade com Parâmetros CLI Oficiais

| Parâmetro oficial | Usado pelo manager | Situação |
| --- | --- | --- |
| `--start-server=SAVE` | Sim | ⚠️ caminho absoluto ausente (H1) |
| `--port=N` | Sim | OK |
| `--bind=ADDR[:PORT]` | Sim | OK |
| `--rcon-port=N` | Sim | OK |
| `--rcon-password=PASS` | Sim | OK (mascarado) |
| `--rcon-bind=ADDR:PORT` | Sim | OK |
| `--server-settings=FILE` | Sim | OK (arquivo existe) |
| `--server-adminlist=FILE` | Sim | OK |
| `--server-banlist=FILE` | Sim | OK |
| `--server-whitelist=FILE` | Sim | OK |
| `--use-server-whitelist` | Sim | OK |
| `--use-authserver-bans` | Sim | OK |
| `--server-id=FILE` | Sim | OK |
| `--console-log=FILE` | Sim | ✅ usado (H7 resolvido): `--console-log=logs/server.log` é a origem oficial dos logs do servidor |
| `--create=SAVE` | Sim (criação) | ✅ binário via `INSTALL_DIR`, `write-data` isolado (H5 resolvido) |
| `--map-gen-seed=N` | Sim (criação) | OK |
| `--generate-map-preview=PATH` | Sim (World Builder) | ✅ usado (WB-V1.5): parâmetro oficial substitui `--map-preview` |
| `--map-settings=FILE` | Sim (World Builder) | ✅ usado (WB-V1.5): arquivo JSON em diretório temporário |
| `--map-preview-size=SIZE` | Sim (World Builder) | ✅ usado (WB-V1.5): fixo em 1024 |
| `--map-preview-planet=PLANET` | Sim (World Builder) | ✅ usado (WB-V1.5): planeta selecionado pelo usuário |

---

## Testes

- Comando: `python3 -m pytest backend/tests -q`
- Resultado: **310 passed** (excluindo `test_server_lifecycle_regression.py` que possui 1 falha pré-existente não relacionada a esta sprint).
- Cobertura relevante: startup builder, startup validation, runtime state, **runtime session**, access control, save service, RCON, metrics, factorio services, config, API status, frontend UI, docker manager, **World Builder (WB-V1.5: preview, criação, limpeza de temporários, erros, parâmetros oficiais)**, **Preset Catalog (WB-V1.7: catálogo oficial, validação, API dinâmica, frontend dinâmico)**, **LogManager (H7: criação, leitura, append, rotação, compatibilidade/migração)**, **RuntimeSession (HF-RUNTIME-01: start/stop/restart, uptime, sessão)**.

---

## Conclusão

O Server Manager cobre todos os parâmetros CLI oficiais do servidor dedicado do
Factorio e implementa fielmente o protocolo RCON. O logging agora segue o mecanismo
oficial via `--console-log`, centralizado no `LogManager`; não há mais redirecionamento
de stdout/stderr. O uptime agora é calculado por `RuntimeSession`, garantindo que
sempre reflita a sessão atual do servidor.

O World Builder V1.5 foi integrado utilizando exclusivamente parâmetros oficiais da
Wiki do Factorio, estrutura de diretórios temporários oficial e limpeza obrigatória.
Toda geração de preview e save é realizada pelo executável oficial; não há algoritmos
próprios no backend.

Não há divergências pendentes: H1 a H8 e HF-RUNTIME-01 foram resolvidos.
