[![CI][ci-shield]][ci-url]
[![PyPI][pypi-shield]][pypi-url]
[![Python 3.10+][python-shield]][python-url]
[![GPL-3.0-only][license-shield]][license]

[English][readme-en] | [Türkçe][readme-tr] | **Русский**

# SiopeChat MCP

[Репозиторий][repository] · [История изменений][changelog] · [Последний релиз][releases] · [SiopeChat][siopechat] · [Лицензия GPL-3.0][license]

Стандартный и экономичный по токенам сервер **Model Context Protocol (MCP)** для [SiopeChat][siopechat] на базе [SiopeChat Backend][siopechat-backend] (`>=1.3.0,<2`). Подключает ИИ-агентов для разработки и десктопные клиенты (Antigravity, Claude Code, Cursor, Codex, Gemini CLI) напрямую к вашим локальным аккаунтам WebAI (ChatGPT, Claude, Gemini, Grok), истории переписок, проектам и сценариям Deep Research при минимальном расходе токенов на стороне клиента.

> **Примечание:** Веб-протоколы провайдеров могут меняться без предупреждения. Проект независимый и не связан с OpenAI, Anthropic, Google или xAI.

## Установка

Требуется Python 3.10 или новее.

```bash
pip install siopechat-mcp
# или через uv:
uv tool install siopechat-mcp
```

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

### Параметры CLI

```text
siopechat-mcp [--transport stdio|streamable-http] [--host 127.0.0.1] [--port 8765] [--data-dir PATH] [--workspace PATH] [--mode deny|read-only|ephemeral|read-write] [--read-only] [--verbose]
siopechat-mcp init [--global] [--workspace PATH] [--data-dir PATH] [--mode deny|read-only|ephemeral|read-write] [--force]
siopechat-mcp policy [--workspace PATH] [--data-dir PATH] [--mode deny|read-only|ephemeral|read-write] [--read-only]
```

## Возможности

- **Общая среда выполнения без дублирования:** Работает напрямую поверх `SiopeBackend` (`AppPaths.resolve()`), разделяя аккаунты, сессии, кэши L1/L2 SQLite и управление параллелизмом с [SiopeChat][siopechat].
- **8 стандартных MCP-инструментов с `ToolAnnotations`:**
  - `siope_auth` — Автоимпорт cookies из браузера по умолчанию в ОС, интерактивный вход через CDP с временным профилем (`mode="login"` для шифрования Windows `v20`) или ручной импорт JSON-cookies.
  - `siope_accounts` — Список аккаунтов, параллельная загрузка каталогов моделей, проверка актуальности сессии, переименование/включение/отключение/удаление или запуск синхронизации метаданных.
  - `siope_ask` — Запрос к одному провайдеру (продолжение `chat_id` или новый/временный чат) либо параллельный опрос нескольких провайдеров (`asyncio.gather` с изоляцией ошибок по целям).
  - `siope_chats` — Список чатов по аккаунтам, чтение истории сообщений через окно SQLite (`tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`), а также создание/переименование/ветвление/перемещение/экспорт/удаление чатов.
  - `siope_projects` — Список проектов (краткая сводка без громоздких инструкций), просмотр инструкций и вложений, управление файлами проекта.
  - `siope_search` — Быстрый поиск в SQLite по чатам, сообщениям, проектам, артефактам и источникам с гибким параметром `limit`.
  - `siope_research` — Запуск, проверка статуса, пауза, отмена или ожидание Deep Research с отправкой прогресса MCP.
  - `siope_files` — Список метаданных и ссылок на артефакты (без вывода содержимого целиком), скачивание артефактов/вложений и ограниченный предпросмотр текста/кода.
- **Экономичный стандартный JSON:** Удаление пустых/null-полей, проекция `fields`, значения по умолчанию `include_thinking=False` / `include_source_snippets=False` и объекты артефактов только с метаданными.
- **Многоуровневая политика, режим только для чтения и ресурсы:** Глобальные (`~/.siopechat/config/mcp-{config,policy}.json`) и проектные (`.siopechat/{config,policy}.json`) правила для `accounts`, `projects`, `chats` (`deny` / `read-only` / `ephemeral` / `read-write`), строгий `--read-only` и MCP-ресурсы `siope://policy`, `siope://accounts`, `siope://projects/{account_key}`, `siope://chat/{chat_id}/tail`, `siope://downloads`.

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

Лицензия GPL-3.0-only. Подробности см. в [LICENSE][license] и [COPYRIGHT][copyright].

[ci-shield]: https://img.shields.io/github/actions/workflow/status/TahsinCr/siopechat-mcp/ci.yml?branch=main&event=push&label=CI&style=for-the-badge&logo=github&logoColor=white
[pypi-shield]: https://img.shields.io/pypi/v/siopechat-mcp?label=PyPI&style=for-the-badge&logo=pypi&logoColor=white
[python-shield]: https://img.shields.io/badge/Python-3.10%2B-3776AB.svg?style=for-the-badge&logo=python&logoColor=white
[license-shield]: https://img.shields.io/badge/license-GPL--3.0--only-blue.svg?style=for-the-badge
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
