[English][readme-en] | [Türkçe][readme-tr] | **Русский**

# SiopeChat MCP

[История изменений][changelog] · [SiopeChat][siopechat] · [SiopeChat Backend][siopechat-backend]

Стандартный и экономичный по токенам сервер **Model Context Protocol (MCP)** для [SiopeChat][siopechat] на базе [SiopeChat Backend][siopechat-backend] (`>=1.3.0,<2`).

Подключает ИИ-агентов для разработки и десктопные клиенты (Antigravity, Claude Code, Cursor, Codex, Gemini CLI) напрямую к вашим локальным аккаунтам WebAI (ChatGPT, Claude, Gemini, Grok), истории переписок, проектам и сценариям Deep Research при минимальном расходе токенов на стороне клиента.

> **Примечание:** Веб-протоколы провайдеров могут меняться без предупреждения. Проект независимый и не связан с OpenAI, Anthropic, Google или xAI.

## Возможности

- **Общая среда выполнения без дублирования:** Работает напрямую поверх `SiopeBackend` (`AppPaths.resolve()`), разделяя аккаунты, сессии, кэши L1/L2 SQLite и управление параллелизмом с SiopeChat.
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
- **Режим только для чтения и ресурсы:** Запуск с `--read-only` для запрета постоянной записи; чтение MCP-ресурсов `siope://accounts` и `siope://projects/{account_key}`.

## Установка

Требуется Python 3.10 или новее.

```bash
pip install siopechat-mcp
# или через uv:
uv tool install siopechat-mcp
```

## Конфигурация MCP-клиента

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
siopechat-mcp [--transport stdio|streamable-http] [--host 127.0.0.1] [--port 8765] [--data-dir PATH] [--read-only] [--verbose]
```

[readme-en]: README.md
[readme-tr]: README-TR.md
[changelog]: CHANGELOG.md
[siopechat]: https://github.com/TahsinCr/siopechat
[siopechat-backend]: https://github.com/TahsinCr/siopechat-backend
