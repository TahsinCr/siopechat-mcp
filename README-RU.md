[![CI][ci-shield]][ci-url]
[![PyPI][pypi-shield]][pypi-url]
[![Python 3.10+][python-shield]][python-url]
[![GPL-3.0-only][license-shield]][license]
[![Sponsor][sponsor-shield]][sponsor-url]

[English][readme-en] | [Türkçe][readme-tr] | **Русский**

# SiopeChat MCP

[Репозиторий][repository] · [Журнал изменений][changelog] · [Последний релиз][releases] · [SiopeChat][siopechat] · [Лицензия GPL-3.0][license]

Стандартный и экономичный по токенам сервер **Model Context Protocol (MCP)** для [SiopeChat][siopechat] на базе [SiopeChat Backend][siopechat-backend] (`>=1.3.1,<2`). Подключает ИИ-агентов и десктопные клиенты (Antigravity, Claude Code, Cursor, Codex, Gemini CLI) напрямую к локальным веб-аккаунтам WebAI (ChatGPT, Claude, Gemini, Grok), истории чатов, проектам и сценариям Deep Research с гранулярным контролем доступа и минимальным расходом токенов.

> **Примечание:** Веб-протоколы провайдеров могут измениться без уведомления. Проект является независимым и не аффилирован с OpenAI, Anthropic, Google или xAI.

## Установка

Требуется Python 3.10 или новее.

### `uv` / `pip` (PyPI)

```bash
uv tool install siopechat-mcp
# или запуск без глобальной установки:
uvx siopechat-mcp --help
# или через pip:
pip install siopechat-mcp
```

### Homebrew (macOS / Linux)

```bash
brew install TahsinCr/tap/siopechat-mcp
```

*(Формула находится в [`siopechat-mcp.rb`](siopechat-mcp.rb); будет доступна в tap после публикации релиза.)*

### Windows (Winget / Установщик) и Arch Linux (AUR) *(Планируется)*

- **Winget:** Шаблон манифеста находится в [`winget.yaml`](winget.yaml) (`winget install TahsinCr.SiopeChatMCP` — планируется в будущих релизах вместе с отдельным установщиком Windows).
- **AUR:** Шаблон пакета находится в [`PKGBUILD`](PKGBUILD) (планируется в будущих релизах).

## Быстрый старт

### `stdio` (Antigravity / Claude Code / Cursor / Codex)

```json
{
  "mcpServers": {
    "siopechat": {
      "command": "siopechat-mcp",
      "args": []
    }
  }
}
```

Для строгого режима «только чтение» или принудительного ограничения режима:

```json
{
  "mcpServers": {
    "siopechat-readonly": {
      "command": "siopechat-mcp",
      "args": ["--read-only"]
    }
  }
}
```

### `streamable-http`

```bash
siopechat-mcp --transport streamable-http --host 127.0.0.1 --port 8765
```

### Параметры CLI

```text
siopechat-mcp [--transport stdio|streamable-http] [--host 127.0.0.1] [--port 8765]
              [--data-dir PATH] [--workspace PATH]
              [--mode deny|read-only|ephemeral|read-write] [--read-only]
              [--verbose] [-V|--version] [-h|--help]

siopechat-mcp init [--global] [--workspace PATH] [--data-dir PATH]
                   [--mode deny|read-only|ephemeral|read-write] [--force]

siopechat-mcp policy [--workspace PATH] [--data-dir PATH]
                     [--mode deny|read-only|ephemeral|read-write] [--read-only]
```

## Конфигурация и политика доступа (`Policy`)

`siopechat-mcp` разделяет **настройки по умолчанию** (`config.json`) и **правила безопасности** (`policy.json`) на два уровня:

| Уровень | Файл конфигурации (`config`) | Файл политики (`policy`) | Примечание |
| --- | --- | --- | --- |
| **Глобальный** | `~/.siopechat/config/mcp-config.json` | `~/.siopechat/config/mcp-policy.json` | Общий для всех проектов; создаётся через `siopechat-mcp init --global` |
| **Локальный проект** | `<проект>/.siopechat/config.json` | `<проект>/.siopechat/policy.json` | Переопределения для конкретного репозитория; создаётся через `siopechat-mcp init` |

> **Порядок поиска рабочей области:** флаг `--workspace PATH` → MCP `roots/list` от клиента → подъём вверх от `cwd` в поисках `.siopechat/` (каталог `~/.siopechat` исключается).

### Режимы доступа

| Режим | Список / Чтение / Поиск | `siope_ask(temporary=True)` | Постоянные чаты / Правка / Auth / Загрузки |
| --- | --- | --- | --- |
| `deny` | Запрещено (`policy_denied`) | Запрещено | Запрещено |
| `read-only` | Разрешено | Запрещено | Запрещено (`--read-only` применяет строго) |
| `ephemeral` | Разрешено | Разрешено | Запрещено |
| `read-write` | Разрешено | Разрешено | Разрешено |

*(Примечание: фильтрация не зависит от режима доступа — любые аккаунты, проекты или чаты со значением `"deny"` всегда скрываются из списков, поиска и ресурсов, даже если `default` установлен в `read-write`, `ephemeral` или `read-only`.)*

### Гарантии безопасности

1. **Монотонное ограничение (без эскалации прав):** Итоговое право вычисляется как `min(cli_cap, global_policy, local_policy)`. Локальный `<проект>/.siopechat/policy.json` может сузить права (например, задать `"default": "read-only"` и разрешить один `project_id`), но **никогда** не может ослабить глобальные ограничения или `--read-only`.
2. **Приоритет областей:** `chat_id` → `project_id` → `account_key` → `default`. Явный `"deny"` на внешнем уровне (`account_key` или `project_id`) нельзя обойти на внутреннем уровне.
3. **Fail-Closed и защита от записи ИИ:** Повреждённый JSON или неверное имя режима автоматически переводят политику в `"deny"` и выводят `error` в `siope://policy`. Ни один MCP-инструмент не может изменять файлы конфигурации или политики.
4. **Глобальный `data_dir`:** Локальный `.siopechat/config.json` может переопределять `default_account`, `default_provider`, `default_model`, `default_effort`, `tool_timeout` и `include_thinking`, тогда как `data_dir` читается только из глобального `mcp-config.json`.

### Пример файлов проекта

`.siopechat/config.json`:

```json
{
  "default_account": "chatgpt:work",
  "default_model": "gpt-5",
  "default_effort": "high",
  "tool_timeout": 120,
  "include_thinking": false
}
```

`.siopechat/policy.json`:

```json
{
  "default": "read-only",
  "accounts": {
    "claude:personal": "deny"
  },
  "projects": {
    "proj_abc123": "read-write"
  },
  "chats": {
    "chat_locked": "read-only"
  }
}
```

Проверить итоговую объединённую политику можно в любой момент:

```bash
siopechat-mcp policy --workspace /path/to/project
```

## Несколько проектов и параллельная работа ИИ

- **Несколько процессов `stdio` (разные окна IDE / агенты):** Каждый агент запускает отдельный процесс `siopechat-mcp` со своей конфигурацией `.siopechat/` и безопасно разделяет общую БД `~/.siopechat/data/siopechat.sqlite3` через SQLite `WAL` (`busy_timeout=5000`).
- **Общий `streamable-http` / Multi-Root сессии:** `PolicyManager` определяет рабочую область для каждой MCP-сессии (`roots/list` кэшируется в `WeakKeyDictionary`) и автоматически применяет изменения `config.json` / `policy.json` по `(mtime_ns, size)` без перезапуска сервера.
- **Лимит активных чатов на аккаунт (`<= 2`):** На каждый аккаунт допускается не более **2 одновременных активных чатов** (свыше 2 автоматически ставятся в очередь), без глобального лимита между разными аккаунтами, с поддержкой `background=True` и `wait_seconds` (`status`, `collect`, `cancel`).

## Возможности

- **Общая среда выполнения без дублирования:** Работает напрямую поверх `SiopeBackend` (`AppPaths.resolve()`), разделяя аккаунты, сессии, кэши L1/L2 SQLite и управление параллелизмом с [SiopeChat][siopechat].
- **8 стандартных MCP-инструментов с `ToolAnnotations`:**
  - `siope_auth` — Автоимпорт cookies из браузера по умолчанию в ОС, интерактивный вход через CDP с временным профилем (`mode="login"` для шифрования Windows `v20`) или ручной импорт JSON-cookies.
  - `siope_accounts` — Список аккаунтов, параллельная загрузка каталогов моделей, сохранение `default_model`/`default_effort`, проверка сессии, переименование/включение/отключение/удаление и синхронизация метаданных.
  - `siope_ask` — Запрос к одному провайдеру (продолжение `chat_id` или новый/временный чат), параллельный опрос нескольких целей, фоновые задачи (`background=True` / `wait_seconds`) и `edit`/`retry`/`cancel`.
  - `siope_chats` — Список чатов по аккаунтам, чтение истории сообщений через окно SQLite (один `chat_id` или пакетный `chat_ids` с `tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`), а также создание/переименование/ветвление/перемещение/экспорт/удаление.
  - `siope_projects` — Список проектов (краткая сводка без громоздких инструкций), просмотр инструкций и вложений, управление файлами проекта.
  - `siope_search` — Быстрый поиск в SQLite по чатам, сообщениям, проектам, артефактам и источникам с гибким параметром `limit`.
  - `siope_research` — Запуск, проверка статуса, пауза, отмена или ожидание Deep Research с отправкой прогресса MCP.
  - `siope_files` — Список метаданных и ссылок на артефакты (без вывода содержимого целиком), скачивание артефактов/вложений и ограниченный предпросмотр текста/кода.
- **5 MCP-ресурсов только для чтения (с фильтрацией политикой):** `siope://policy`, `siope://accounts`, `siope://projects/{account_key}`, `siope://chat/{chat_id}/tail` и `siope://downloads`.
- **Экономичный стандартный JSON:** Удаление пустых/null-полей, проекция `fields`, значения по умолчанию `include_thinking=False` / `include_source_snippets=False` и объекты артефактов только с метаданными.

## Разработка

```bash
ruff check src tests
ruff format --check src tests
python -m unittest discover -s tests -p "test_*.py" -v
```

## Зависимости

- [MCP Python SDK][mcp-repo] — Официальная реализация протокола `MCPServer` (`stdio` и `streamable-http`)
- [SiopeChat Backend][siopechat-backend] — Чистое асинхронное управление аккаунтами, хранение в SQLite `WAL`, кэширование L1/L2 и оркестрация WebAI
- [orjson][orjson-repo] — Быстрая сериализация JSON для компактных ответов инструментов

Лицензировано под GPL-3.0-only. См. [LICENSE][license] и [COPYRIGHT][copyright].

[ci-shield]: https://img.shields.io/github/actions/workflow/status/TahsinCr/siopechat-mcp/ci.yml?branch=main&event=push&label=CI&style=for-the-badge&logo=github&logoColor=white
[pypi-shield]: https://img.shields.io/pypi/v/siopechat-mcp?label=PyPI&style=for-the-badge&logo=pypi&logoColor=white
[python-shield]: https://img.shields.io/badge/Python-3.10%2B-3776AB.svg?style=for-the-badge&logo=python&logoColor=white
[license-shield]: https://img.shields.io/badge/license-GPL--3.0--only-blue.svg?style=for-the-badge
[sponsor-shield]: https://img.shields.io/badge/Sponsor-EA4AAA?style=for-the-badge&logo=githubsponsors&logoColor=white
[sponsor-url]: https://github.com/sponsors/TahsinCr
[ci-url]: https://github.com/TahsinCr/siopechat-mcp/actions/workflows/ci.yml
[pypi-url]: https://pypi.org/project/siopechat-mcp/
[python-url]: https://www.python.org/downloads/
[readme-en]: README.md
[readme-tr]: README-TR.md
[repository]: https://github.com/TahsinCr/siopechat-mcp
[changelog]: CHANGELOG.md
[releases]: https://github.com/TahsinCr/siopechat-mcp/releases/latest
[siopechat]: https://github.com/TahsinCr/siopechat
[siopechat-backend]: https://github.com/TahsinCr/siopechat-backend
[license]: LICENSE
[copyright]: COPYRIGHT
[mcp-repo]: https://github.com/modelcontextprotocol/python-sdk
[orjson-repo]: https://github.com/ijl/orjson
