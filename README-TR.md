[![CI][ci-shield]][ci-url]
[![PyPI][pypi-shield]][pypi-url]
[![Python 3.10+][python-shield]][python-url]
[![GPL-3.0-only][license-shield]][license]
[![Sponsor][sponsor-shield]][sponsor-url]

[English][readme-en] | **Türkçe** | [Русский][readme-ru]

# SiopeChat MCP

[Depo][repository] · [Değişiklik Günlüğü][changelog] · [Son Sürüm][releases] · [SiopeChat][siopechat] · [GPL-3.0 Lisansı][license]

[SiopeChat][siopechat] için [SiopeChat Backend][siopechat-backend] (`>=1.3.1,<2`) tabanlı standart ve token verimli **Model Context Protocol (MCP)** sunucusu. Yapay zeka kodlama ajanlarını ve masaüstü istemcilerini (Antigravity, Claude Code, Cursor, Codex, Gemini CLI) doğrudan yerel WebAI hesaplarınıza (ChatGPT, Claude, Gemini, Grok), sohbet geçmişlerinize, projelerinize ve Deep Research iş akışlarınıza bağlar; bunu yaparken ince ayarlı erişim politikaları uygular ve istemci token tüketimini düşük tutar.

> **Not:** Sağlayıcı web protokolleri önceden haber verilmeden değişebilir. Bu proje bağımsızdır; OpenAI, Anthropic, Google veya xAI ile bağlantılı değildir.

## Kurulum

Python 3.10 veya üzeri gerektirir.

### `uv` / `pip` (PyPI)

```bash
uv tool install siopechat-mcp
# veya global kurulum yapmadan doğrudan çalıştırmak için:
uvx siopechat-mcp --help
# veya pip ile:
pip install siopechat-mcp
```

### Homebrew (macOS / Linux)

```bash
brew install TahsinCr/tap/siopechat-mcp
```

*(Formül tanımı [`siopechat-mcp.rb`](siopechat-mcp.rb) dosyasındadır; sürüm yayınlandığında tap üzerinden kullanılabilir.)*

### Windows (Winget / Yükleyici) ve Arch Linux (AUR) *(Planlanan)*

- **Winget:** Paket şablonu [`winget.yaml`](winget.yaml) dosyasındadır (`winget install TahsinCr.SiopeChatMCP` — sonraki sürümlerde bağımsız Windows yükleyicisi ile birlikte planlanmaktadır).
- **AUR:** Paketleme şablonu [`PKGBUILD`](PKGBUILD) dosyasındadır (sonraki sürümler için planlanmaktadır).

## Hızlı Başlangıç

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

Katı salt okunur modu veya belirli bir politika modunu/çalışma alanını zorlamak için:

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

### CLI Başvurusu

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

## Yapılandırma ve Erişim Politikası (`Policy`)

`siopechat-mcp`, **varsayılan ayarları** (`config.json`) ve **güvenlik kurallarını** (`policy.json`) iki katmanda ayırır:

| Katman | Ayar Dosyası (`config`) | Politika Dosyası (`policy`) | Açıklama |
| --- | --- | --- | --- |
| **Global** | `~/.siopechat/config/mcp-config.json` | `~/.siopechat/config/mcp-policy.json` | Tüm projelerde geçerlidir; `siopechat-mcp init --global` ile oluşturulur |
| **Proje / Yerel** | `<proje>/.siopechat/config.json` | `<proje>/.siopechat/policy.json` | Yalnızca o repo/çalışma alanına özeldir; `siopechat-mcp init` ile oluşturulur |

> **Çalışma alanı keşif sırası:** `--workspace PATH` bayrağı → istemcinin bildirdiği MCP `roots/list` → `cwd` üzerinden yukarı doğru `.siopechat/` araması (`~/.siopechat` dizini özellikle atlanır).

### Erişim Modları

| Mod | Listeleme / Okuma / Arama | `siope_ask(temporary=True)` | Kalıcı Sohbet / Düzenleme / Auth / İndirme |
| --- | --- | --- | --- |
| `deny` | Engelli (`policy_denied`) | Engelli | Engelli |
| `read-only` | İzinli | Engelli | Engelli (`--read-only` bu modu katı uygular) |
| `ephemeral` | İzinli | İzinli | Engelli |
| `read-write` | İzinli | İzinli | İzinli |

*(Not: Filtreleme erişim modlarından bağımsızdır—`default` ister `read-write`, ister `ephemeral` veya `read-only` olsun, `"deny"` verilen hesap, proje veya sohbetler listeleme, arama ve kaynak çıktılarından her zaman gizlenir.)*

### Güvenlik İlkeleri

1. **Monotonik Kısıtlama (Yetki Yükseltme Yok):** Efektif izin `min(cli_cap, global_policy, local_policy)` şeklinde hesaplanır. Yerel `<proje>/.siopechat/policy.json` erişimi daha da daraltabilir (ör. `"default": "read-only"` yapıp tek bir `project_id`'ye yazma açabilir), ancak global sınırı veya `--read-only` bayrağını **asla gevşetemez**.
2. **Kapsam Önceliği:** Her katman içinde `chat_id` → `project_id` → `account_key` → `default`. Dış kapsamdaki (`account_key` veya `project_id`) açık bir `"deny"` kuralı iç kapsam tarafından aşılamaz.
3. **Hata Durumunda Güvenli Kapanma (Fail-Closed) ve AI Koruması:** Bozuk JSON veya geçersiz mod adı durumunda politika otomatik `"deny"` moduna kilitlenir ve `siope://policy` içinde `error` alanı döner. Hiçbir MCP aracı ayar/politika dosyalarını değiştiremez.
4. **Yalnızca Global `data_dir`:** Yerel `.siopechat/config.json` dosyası `default_account`, `default_provider`, `default_model`, `default_effort`, `tool_timeout` ve `include_thinking` alanlarını ezebilir; güvenlik gereği `data_dir` yalnızca global `mcp-config.json` içinden okunur.

### Örnek Proje Dosyaları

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

Birleştirilmiş aktif politikayı ve varsayılanları istediğiniz zaman inceleyin:

```bash
siopechat-mcp policy --workspace /yol/proje
```

## Çoklu Proje ve Çoklu AI Eşzamanlılığı

- **Birden Fazla `stdio` Süreci (Farklı IDE Pencereleri / Ajanlar):** Her ajan kendi çalışma alanındaki `.siopechat/` ayar ve politikasıyla ayrı süreç olarak çalışır; ortak `~/.siopechat/data/siopechat.sqlite3` veritabanını SQLite `WAL` (`busy_timeout=5000`) üzerinden güvenle paylaşır.
- **Paylaşılan `streamable-http` / Çoklu-Root Oturumları:** `PolicyManager` her MCP oturumu için çalışma alanını `roots/list` üzerinden çözümler (`WeakKeyDictionary` ile önbellekler) ve `config.json` / `policy.json` değişikliklerini `(mtime_ns, size)` imzasıyla sunucuyu yeniden başlatmadan anında uygular (**hot-reload**).
- **Hesap Başına Aktif Sohbet Limiti (`<= 2`):** Her hesap aynı anda en fazla **2 aktif sohbeti** destekler (2'nin üzeri otomatik sıraya alınır); **farklı hesaplar arasında genel sınır yoktur**. Uzun işlemler için `background=True` ve `wait_seconds` (`status`, `collect`, `cancel`) desteklenir.

## Özellikler

- **Tekrarsız Ortak Çalışma Zamanı:** Doğrudan `SiopeBackend` (`AppPaths.resolve()`) üzerinde çalışır; hesapları, oturumları, L1/L2 SQLite önbelleklerini ve eşzamanlılık kontrollerini [SiopeChat][siopechat] ile paylaşır.
- **`ToolAnnotations` Destekli 8 Standart MCP Aracı:**
  - `siope_auth` — İşletim sisteminin varsayılan tarayıcısından otomatik çerez içe aktarma, etkileşimli geçici profil CDP girişi (Windows `v20` şifrelemesi için `mode="login"`) veya manuel JSON çerez içe aktarma.
  - `siope_accounts` — Hesapları listeleme, paralel model kataloglarını çekme, varsayılan `model`/`effort` tercihlerini kaydetme, oturum tazeliğini doğrulama, yeniden adlandırma/etkinleştirme/devre dışı bırakma/silme veya metadata senkronizasyonu tetikleme.
  - `siope_ask` — Tek bir sağlayıcıya (`chat_id` devamı veya yeni/geçici sohbet) sorma, birden fazla hesap/sağlayıcıya paralel fan-out, arka planda çalıştırma (`background=True` / `wait_seconds`) ve mesaj `edit`/`retry`/`cancel` işlemleri.
  - `siope_chats` — Hesaplar arası sohbet listeleme, SQLite pencerelemeli mesaj geçmişi okuma (tek `chat_id` veya paralel `chat_ids` ile `tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`) veya sohbet oluşturma/yeniden adlandırma/dallandırma/taşıma/dışa aktarma/silme.
  - `siope_projects` — Projeleri listeleme (hacimli talimatlar olmadan özet), talimat ve ekleri inceleme ve proje dosyalarını yönetme.
  - `siope_search` — Esnek `limit` ile sohbetler, mesajlar, projeler, artifact'lar ve kaynaklar üzerinde hızlı SQLite araması.
  - `siope_research` — MCP ilerleme bildirimleriyle Deep Research başlatma, durum sorgulama, duraklatma, iptal etme veya bekleme.
  - `siope_files` — Artifact metadata ve bağlantılarını listeleme (satır içi gövdeyi dökmeden), artifact/ek indirme ve sınırlı metin/kod önizleme.
- **5 Salt Okunur MCP Kaynağı (Politika Filtreli):** `siope://policy`, `siope://accounts`, `siope://projects/{account_key}`, `siope://chat/{chat_id}/tail` ve `siope://downloads`.
- **Token Verimli Standart JSON:** Boş/null alan budama, `fields` alan seçimi, varsayılan `include_thinking=False` / `include_source_snippets=False` ve yalnızca metadata dönen artifact nesneleri.

## Geliştirme

```bash
ruff check src tests
ruff format --check src tests
python -m unittest discover -s tests -p "test_*.py" -v
```

## Bağımlılıklar

- [MCP Python SDK][mcp-repo] — Resmi `MCPServer` protokol uygulaması (`stdio` ve `streamable-http`)
- [SiopeChat Backend][siopechat-backend] — Saf asenkron hesap yönetimi, SQLite `WAL` kalıcılığı, L1/L2 önbellekleme ve WebAI orkestrasyonu
- [orjson][orjson-repo] — Kompakt araç yanıtları için hızlı JSON serileştirme

GPL-3.0-only lisansı altında lisanslanmıştır. Ayrıntılar için [LICENSE][license] ve [COPYRIGHT][copyright] dosyalarına bakın.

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
[readme-ru]: README-RU.md
[repository]: https://github.com/TahsinCr/siopechat-mcp
[changelog]: CHANGELOG.md
[releases]: https://github.com/TahsinCr/siopechat-mcp/releases/latest
[siopechat]: https://github.com/TahsinCr/siopechat
[siopechat-backend]: https://github.com/TahsinCr/siopechat-backend
[license]: LICENSE
[copyright]: COPYRIGHT
[mcp-repo]: https://github.com/modelcontextprotocol/python-sdk
[orjson-repo]: https://github.com/ijl/orjson
