[![CI][ci-shield]][ci-url]
[![PyPI][pypi-shield]][pypi-url]
[![Python 3.10+][python-shield]][python-url]
[![GPL-3.0-only][license-shield]][license]
[![Sponsor][sponsor-shield]][sponsor-url]

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-tahsincr-siopechat-mcp-93b9edda/badge.svg)](https://www.tensorblock.co/mcp/servers/github-tahsincr-siopechat-mcp-93b9edda)

[English][readme-en] | [Türkçe][readme-tr] | **Русский**

# SiopeChat MCP

[Репозиторий][repository] · [Список изменений][changelog] · [Последний релиз][releases] · [SiopeChat][siopechat] · [SiopeChat Backend][siopechat-backend] · [Лицензия GPL-3.0][license]

**Подключите Antigravity, Claude Code, Cursor и Codex напрямую к вашим локальным веб-сессиям ChatGPT, Gemini, Claude и Grok.**

Предоставьте агентным средам прямой, защищённый политиками доступ к вашим существующим WebAI-аккаунтам, истории чатов, проектам и Deep Research — с общим локальным архивом SQLite из [SiopeChat][siopechat] и минимальным расходом токенов на стороне клиента.

![Живая синхронизация между SiopeChat и Claude Code через SiopeChat MCP](assets/mcp-side-by-side-sync.gif)

> **О границах применения:** SiopeChat MCP — независимый сервер Model Context Protocol (MCP) для веб-чатов. Он использует ваши текущие сессии браузера и **не требует официальных API-ключей для разработчиков**. Доступные модели, функции и лимиты использования зависят от вашей веб-подписки и уровня аккаунта у провайдера. Веб-протоколы провайдеров могут изменяться без предупреждения; проект не связан с OpenAI, Anthropic, Google или xAI.
>
> **Примечание о провайдерах и квотах:** ChatGPT и Claude расходуют единую квоту (work-mode) и делят лимиты аккаунта; у Gemini отдельная веб-квота. В качестве временного исключения ChatGPT модели `-wm` недоступны во временных чатах и проектах с изолированной памятью; для экономии квоты предпочитайте модели `instant` в режиме chatmode (например, `gpt-6-2-instant`).

> **Примечание о Gemini:** Google усилил проверки от ботов в новом веб-потоке Gemini. Поскольку SiopeChat не запускает скрытый браузер и не пытается обходить эти проверки, внутри используется устоявшийся прямой веб-метод. Временные чаты Gemini обычно работают быстро, тогда как сохранённые чаты и продолжения иногда отвечают медленнее браузера или требуют обновления входа (например, при `code=1097`).

[Ключевые возможности][features] · [Экосистема SiopeChat][ecosystem] · [Установка][install] · [Обновление][updates] · [Быстрый старт][quickstart] · [Инструменты и ресурсы MCP][tools] · [Политика доступа][policy] · [Архитектура и конкурентность][architecture] · [Зависимости][dependencies]

---

## Ключевые возможности

### Единая среда выполнения без дублирования и сколько угодно аккаунтов

Построенный напрямую поверх [SiopeChat Backend][siopechat-backend], `siopechat-mcp` разделяет одно и то же локальное состояние с терминальным рабочим пространством [SiopeChat][siopechat] — агенты и терминал всегда остаются синхронизированными.

- **Единый локальный источник данных:** Использует ту же базу `siopechat.sqlite3` (SQLite `WAL`), браузерные сессии, L1/L2-кеши и каталог проектов — без дублирования и повторных синхронизаций.
- **Неограниченное число аккаунтов:** Подключайте сколько угодно аккаунтов разных провайдеров (ChatGPT, Gemini, Claude, Grok) или несколько аккаунтов одного провайдера — один раз в терминале или напрямую через `siope_auth`.
- **Бесшовная работа между инструментами:** Откройте диалог в SiopeChat, попросите кодинг-агента прочитать последние сообщения или продолжить ветку — обновления мгновенно появляются в обоих окнах.

---

### Параллельный fan-out по провайдерам и фоновые задачи

Обращайтесь к одной модели или рассылайте один вопрос сразу нескольким провайдерам параллельно — без API-ключей, переключения вкладок и блокировки рабочего цикла агента.

![Параллельный fan-out через siope_ask по нескольким провайдерам в Claude Code](assets/mcp-parallel-fanout.gif)

- **Точечный запрос или параллельный fan-out (`siope_ask`):** Продолжайте существующий `chat_id`, начинайте новый чат или отправляйте один запрос одновременно в ChatGPT, Claude, Gemini и Grok для сравнения архитектурных решений.
- **Временные чаты для быстрой проверки:** Передавайте `temporary=True` для быстрых перекрёстных проверок и второго мнения без засорения локального архива.
- **Неблокирующее фоновое выполнение:** Запускайте длительные запросы и Deep Research асинхронно (`background=True`, `wait_seconds`, `status`, `collect`, `cancel`) с лимитом **до 2 одновременных активных чатов на аккаунт** и **без глобального ограничения между разными аккаунтами**.

---

### Строгий многослойный контроль доступа (Fail-Closed)

Держите личные переписки в тайне, а рабочие проекты под защитой — с явными и проверяемыми ограничениями, которые агент не способен обойти.

![Многослойная политика доступа и fail-closed ограничения в SiopeChat MCP](assets/mcp-policy-guardrails.gif)

- **Конфигурация отделена от безопасности:** Настройки по умолчанию (`config.json`) отделены от правил доступа (`policy.json`) на глобальном (`~/.siopechat/config/`) и проектном (`.siopechat/`) уровнях.
- **Гранулярные уровни прав:** Задавайте режимы `deny`, `read-only`, `ephemeral` или `read-write` для аккаунтов, проектов и отдельных чатов — запрещённые аккаунты скрываются полностью, а недопустимые операции записи или удаления блокируются структурированной ошибкой `policy_denied`.
- **Монотонная модель fail-closed:** Локальные правила проекта могут только сужать глобальные разрешения, но никогда не расширять их; ни один инструмент MCP не может изменять файлы конфигурации или политики, а итоговые правила проверяются командой `siopechat-mcp policy`.

---

### Экономичный стандартный JSON

Спроектирован специально для бережного расхода контекстного окна агентных сред:

- **Компактная сериализация:** Автоматическое удаление пустых и `null`-полей, а также проекция `fields`, полностью пропускающая сериализацию исключённых блоков.
- **Экономные значения по умолчанию:** `include_thinking=False` и `include_source_snippets=False` по умолчанию — объёмные рассуждения и фрагменты веб-источников запрашиваются только при явной необходимости.
- **Оконное чтение из SQLite и метаданные артефактов:** Читайте точные срезы истории (`tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`) и получайте компактные метаданные артефактов без выгрузки бинарного содержимого.

---

## Экосистема SiopeChat

SiopeChat MCP входит в модульную линейку инструментов с общей локальной базой данных, сессиями аккаунтов и структурой проектов:

| Компонент | Роль | Статус / Когда использовать |
| --- | --- | --- |
| **SiopeChat Desktop** | Нативное десктопное приложение | *В будущем* — графический клиент поверх общего backend |
| **SiopeChat Mobile** | Мобильное приложение (iOS / Android) | *В будущем* — мобильный клиент с опциональной синхронизацией с сервером |
| **[SiopeChat][siopechat]** | Терминальное рабочее пространство на Textual с разделением панелей | Для ежедневной работы с моделями, сравнения ответов, ведения проектов и исследований |
| **[SiopeChat MCP][repository]** *(этот репозиторий)* | Стандартный, экономичный по токенам сервер Model Context Protocol (MCP) | Для подключения агентных сред (Antigravity, Claude Code, Cursor, Codex) напрямую к вашим локальным аккаунтам SiopeChat, истории чатов, проектам и Deep Research |
| **SiopeChat Bridge** | Внешние интеграции (Telegram, Discord, `ntfy`) | *В будущем* — мост для удалённых чатов и уведомлений |
| **SiopeChat Server** | Самостоятельный сервер (Docker / HTTP + WebSocket) | *В будущем* — безопасный удалённый доступ и синхронизация устройств |
| **[SiopeChat Backend][siopechat-backend]** | Общий backend-движок и SDK | Для создания собственных интерфейсов, скриптов автоматизации или ботов на базе SiopeChat |

Все три компонента используют общую базу `siopechat.sqlite3` и единую конфигурацию сессий: аккаунт, подключённый в терминале, сразу доступен через MCP-сервер, и наоборот.

---

## Установка

Требуется **Python 3.10+**.

### PyPI (`uv`, `pipx` или `pip`) — Linux / macOS / Windows

```sh
# через uv (рекомендуется):
uv tool install siopechat-mcp

# или запуск без глобальной установки:
uvx siopechat-mcp --help

# или через pipx:
pipx install siopechat-mcp

# или напрямую через pip:
python -m pip install -U siopechat-mcp
```

### Homebrew (macOS и Linux)

```sh
brew install TahsinCr/tap/siopechat-mcp
```

<details>
<summary><strong>Установка из исходников, Windows (Winget / MSI) или Arch Linux (PKGBUILD)</strong></summary>

**Из исходного кода (через `uv`):**

```sh
git clone https://github.com/TahsinCr/siopechat-mcp.git
cd siopechat-mcp
uv sync
uv run siopechat-mcp --help
```

- **Windows (Winget / `.msi`):** Шаблоны манифеста и WiX находятся в [`winget.yaml`](winget.yaml) и [`siopechat-mcp.wxs`](siopechat-mcp.wxs) (`winget install TahsinCr.SiopeChatMCP` — запланировано для ближайших релизов).
- **Arch Linux (AUR):** Шаблон сборки доступен в [`PKGBUILD`](PKGBUILD).

</details>

---

## Обновление

Проверить установленную версию можно командой `siopechat-mcp --version`, а обновиться — через менеджер пакетов, которым выполнялась установка:

- **`uv tool` / `pipx` / `pip`:** `uv tool upgrade siopechat-mcp`, `pipx upgrade siopechat-mcp` или `python -m pip install -U siopechat-mcp` *(при запуске через `uvx` используйте `uvx --refresh siopechat-mcp`)*.
- **Homebrew (macOS и Linux):** `brew upgrade siopechat-mcp`
- **Windows (`winget` / `.msi`):** `winget upgrade TahsinCr.SiopeChatMCP` или установите свежий `.msi` со страницы [Последний релиз][releases].

---

## Быстрый старт

### `stdio` (Antigravity / Claude Code / Cursor / Codex)

Добавьте `siopechat` в файл конфигурации MCP вашего агента:

- **Antigravity:** `~/.gemini/config/mcp_config.json` *(macOS/Linux)* или `%USERPROFILE%\.gemini\config\mcp_config.json` *(Windows)*
- **Claude Code:** `~/.claude.json` *(macOS/Linux)*, `%USERPROFILE%\.claude.json` *(Windows)* или `<проект>/.mcp.json` — либо выполните `claude mcp add siopechat -- siopechat-mcp`
- **Cursor:** `~/.cursor/mcp.json` *(macOS/Linux)*, `%USERPROFILE%\.cursor\mcp.json` *(Windows)* или `<проект>/.cursor/mcp.json`
- **Codex:** `~/.codex/config.toml` *(macOS/Linux)*, `%USERPROFILE%\.codex\config.toml` *(Windows)* или `<проект>/.codex/config.toml` *(формат TOML: секция `[mcp_servers.siopechat]` с `command = "siopechat-mcp"`, либо `codex mcp add siopechat -- siopechat-mcp`)*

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

Для строгого режима «только чтение» или фиксации режима/рабочей области:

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

```sh
siopechat-mcp --transport streamable-http --host 127.0.0.1 --port 8765
```

### Справка по CLI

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

---

## Инструменты и ресурсы MCP

### 8 стандартных инструментов MCP (с `ToolAnnotations`)

| Инструмент | Возможности |
| --- | --- |
| **`siope_auth`** | Автоимпорт cookie из браузера по умолчанию, интерактивный вход через временный профиль CDP (`mode="login"` для шифрования `v20` в Windows) или ручной импорт JSON-файла cookie |
| **`siope_accounts`** | Список аккаунтов, параллельная загрузка каталогов моделей, сохранение `model`/`effort` по умолчанию, проверка свежести сессии, переименование/включение/отключение/удаление и синхронизация метаданных |
| **`siope_ask`** | Запрос к одному провайдеру (продолжение `chat_id` или новый/временный чат), параллельный fan-out по нескольким аккаунтам/провайдерам, фоновый запуск (`background=True` / `wait_seconds`) и действия `edit`/`retry`/`cancel` |
| **`siope_chats`** | Список чатов по аккаунтам, оконное чтение истории из SQLite (один `chat_id` или пакетный `chat_ids` с `tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`), создание/переименование/ветвление/перенос/экспорт/удаление |
| **`siope_projects`** | Компактный список проектов (без громоздких инструкций), просмотр инструкций и вложений, управление файлами проекта |
| **`siope_search`** | Быстрый поиск в SQLite по чатам, сообщениям, проектам, артефактам и источникам с гибким `limit` |
| **`siope_research`** | Запуск, проверка статуса, пауза, отмена и ожидание Deep Research с обновлениями прогресса MCP |
| **`siope_files`** | Список метаданных и ссылок артефактов (без выгрузки содержимого), скачивание артефактов/вложений и ограниченное предпросмотр-чтение текста и кода |

### 5 ресурсов MCP «только для чтения» (с фильтрацией по политике)

- `siope://policy` — Итоговая эффективная политика доступа и диагностика активной рабочей области
- `siope://accounts` — Включённые и разрешённые аккаунты
- `siope://projects/{account_key}` — Проекты аккаунта, видимые в рамках текущей политики
- `siope://chat/{chat_id}/tail` — Последние сообщения разрешённого чата
- `siope://downloads` — Локально загруженные артефакты и вложения с учётом политики

---

## Конфигурация и политика доступа

`siopechat-mcp` разделяет **параметры по умолчанию** (`config.json`) и **правила безопасности** (`policy.json`) на общий глобальный уровень и переопределения рабочей области для конкретного репозитория:

| Уровень | Файлы конфигурации и политики | Команда инициализации |
| --- | --- | --- |
| **Глобальный** | `~/.siopechat/config/mcp-config.json`<br>`~/.siopechat/config/mcp-policy.json` | `siopechat-mcp init --global` |
| **Рабочая область** | `<проект>/.siopechat/config.json`<br>`<проект>/.siopechat/policy.json` | `siopechat-mcp init` |

> **Порядок определения рабочей области:** флаг `--workspace PATH` → список `roots/list` от MCP-клиента → подъём вверх от `cwd` в поисках `.siopechat/` (`~/.siopechat` явно пропускается).

### Режимы доступа

| Режим | Список / Чтение / Поиск | Временный запрос (`temporary=True`) | Запись / Правка / Auth / Загрузки |
| --- | :---: | :---: | :---: |
| `deny` | Запрещено | Запрещено | Запрещено |
| `read-only` | Разрешено | Запрещено | Запрещено |
| `ephemeral` | Разрешено | Разрешено | Запрещено |
| `read-write` | Разрешено | Разрешено | Разрешено |

> Заблокированные вызовы возвращают структурированную ошибку `policy_denied`, а флаг `--read-only` строго фиксирует режим `read-only` глобально. Любой аккаунт, проект или чат с правилом `"deny"` также скрывается из списков, поиска и ресурсов независимо от значения `default`.

### Инварианты безопасности

1. **Монотонное ограничение (без повышения прав):** Итоговое разрешение вычисляется как `min(cli_cap, global_policy, local_policy)`. Локальный `<проект>/.siopechat/policy.json` может дополнительно сузить доступ (например, задать `"default": "read-only"` и разрешить один `project_id`), но **никогда** не ослабляет глобальные ограничения или `--read-only`.
2. **Приоритет областей:** Внутри каждого уровня действует порядок `chat_id` → `project_id` → `account_key` → `default`. Явный `"deny"` на внешнем уровне (`account_key` или `project_id`) нельзя обойти на внутреннем.
3. **Fail-Closed и защита от записи ИИ:** Повреждённый JSON или неверное имя режима безопасно закрывают доступ (`"deny"`) и выводят поле `error` в `siope://policy`. Ни один инструмент MCP не может изменять файлы конфигурации или политики.
4. **Только глобальный `data_dir`:** Локальный `config.json` может переопределять `default_account`, `default_provider`, `default_model`, `default_effort`, `tool_timeout` и `include_thinking`, тогда как `data_dir` принимается только из глобального `mcp-config.json`.

### Пример файлов рабочей области

`.siopechat/config.json`:

```json
{
  "default_account": "chatgpt:work",
  "default_model": "gpt-6-2-thinking",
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

Проверить итоговую объединённую политику и значения по умолчанию можно в любой момент:

```sh
siopechat-mcp policy --workspace /путь/к/проекту
```

---

## Техническая архитектура, конкурентность и разработка

### Конкурентная работа нескольких проектов и ИИ-агентов

- **Несколько процессов `stdio` (разные окна IDE / агенты):** Каждый агент запускает собственный процесс `siopechat-mcp` с политикой своей рабочей области `.siopechat/`, безопасно разделяя `~/.siopechat/data/siopechat.sqlite3` через SQLite `WAL` (`busy_timeout=5000`).
- **Общий `streamable-http` / мультикорневые сессии:** `PolicyManager` определяет корни рабочей области для каждой MCP-сессии (`roots/list` кешируется в `WeakKeyDictionary`) и автоматически подхватывает правки `config.json` / `policy.json` по сигнатуре `(mtime_ns, size)` без перезапуска сервера.
- **Ограничение активных чатов на аккаунт (`<= 2`):** Для каждого аккаунта действует лимит **не более 2 одновременных активных чатов** (семафор `asyncio.Semaphore(2)` с подсчётом ссылок на аккаунт, остальные автоматически ставятся в очередь) при **отсутствии глобального лимита между разными аккаунтами**, плюс передача фоновых задач через `background=True` и `wait_seconds` (`status`, `collect`, `cancel`).

### Разработка

```sh
ruff check src tests
ruff format --check src tests
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## Зависимости

SiopeChat MCP построен на чёткой многослойной архитектуре:

- **[SiopeChat Backend][siopechat-backend]** — Асинхронные прикладные сервисы на чистом `asyncio`, архив SQLite `WAL`, кеширование L1/L2, управление каталогами ОС и оркестрация WebAI
  - **[WebAI Provider][webai-provider]** — Независимые Python-клиенты для веб-сессий ChatGPT, Gemini, Claude и Grok, извлечение cookie из браузеров и вход через CDP
  - **Семейство Flow** — [FlowCoord][flowcoord] *(конкурентность, отказоустойчивость, планирование и владение ресурсами)*, [FlowEvent][flowevent] *(внутрипроцессная доставка событий)* и [FlowPipeline][flowpipeline] *(синхронные и асинхронные конвейеры данных и потоков)*
- **[MCP Python SDK][mcp-repo]** — Официальная реализация протокола `MCPServer` (`stdio` и `streamable-http`)
- **[orjson][orjson-repo]** — Быстрая JSON-сериализация для компактных, экономичных по токенам ответов инструментов

Распространяется по лицензии GPL-3.0-only. Подробнее см. [LICENSE][license] и [COPYRIGHT][copyright].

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
[webai-provider]: https://github.com/TahsinCr/webai-provider
[flowcoord]: https://github.com/TahsinCr/python-flowcoord
[flowevent]: https://github.com/TahsinCr/python-flowevent
[flowpipeline]: https://github.com/TahsinCr/python-flowpipeline
[license]: LICENSE
[copyright]: COPYRIGHT
[mcp-repo]: https://github.com/modelcontextprotocol/python-sdk
[orjson-repo]: https://github.com/ijl/orjson
[features]: #ключевые-возможности
[ecosystem]: #экосистема-siopechat
[install]: #установка
[updates]: #обновление
[quickstart]: #быстрый-старт
[tools]: #инструменты-и-ресурсы-mcp
[policy]: #конфигурация-и-политика-доступа
[architecture]: #техническая-архитектура-конкурентность-и-разработка
[dependencies]: #зависимости
