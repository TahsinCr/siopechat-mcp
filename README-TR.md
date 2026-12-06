[![CI][ci-shield]][ci-url]
[![PyPI][pypi-shield]][pypi-url]
[![Python 3.10+][python-shield]][python-url]
[![GPL-3.0-only][license-shield]][license]

[English][readme-en] | **Türkçe** | [Русский][readme-ru]

# SiopeChat MCP

[Depo][repository] · [Değişiklik Günlüğü][changelog] · [Son Sürüm][releases] · [SiopeChat][siopechat] · [GPL-3.0 Lisansı][license]

[SiopeChat][siopechat] için [SiopeChat Backend][siopechat-backend] (`>=1.3.0,<2`) üzerine inşa edilmiş standart ve token verimli **Model Context Protocol (MCP)** sunucusu. Yapay zeka kodlama ajanlarını ve masaüstü istemcilerini (Antigravity, Claude Code, Cursor, Codex, Gemini CLI) doğrudan yerel WebAI hesaplarınıza (ChatGPT, Claude, Gemini, Grok), sohbet geçmişlerinize, projelerinize ve Deep Research iş akışlarına bağlarken istemci tarafındaki token tüketimini düşük tutar.

> **Not:** Sağlayıcıların web protokolleri önceden haber verilmeksizin değişebilir. Bu proje bağımsızdır; OpenAI, Anthropic, Google veya xAI ile resmi bir bağlantısı yoktur.

## Kurulum

Python 3.10 veya üzeri gerekir.

```bash
pip install siopechat-mcp
# veya uv ile:
uv tool install siopechat-mcp
```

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

### CLI Seçenekleri

```text
siopechat-mcp [--transport stdio|streamable-http] [--host 127.0.0.1] [--port 8765] [--data-dir PATH] [--workspace PATH] [--mode deny|read-only|ephemeral|read-write] [--read-only] [--verbose]
siopechat-mcp init [--global] [--workspace PATH] [--data-dir PATH] [--mode deny|read-only|ephemeral|read-write] [--force]
siopechat-mcp policy [--workspace PATH] [--data-dir PATH] [--mode deny|read-only|ephemeral|read-write] [--read-only]
```

## Özellikler

- **Tekrarsız Ortak Çalışma Zamanı:** Doğrudan `SiopeBackend` (`AppPaths.resolve()`) üzerinde çalışır; hesapları, oturumları, L1/L2 SQLite önbelleklerini ve eşzamanlılık kontrollerini [SiopeChat][siopechat] ile paylaşır.
- **`ToolAnnotations` Destekli 8 Standart MCP Aracı:**
  - `siope_auth` — İşletim sisteminin varsayılan tarayıcısından otomatik çerez içe aktarma, etkileşimli geçici profil CDP girişi (Windows `v20` şifrelemesi için `mode="login"`) veya manuel JSON çerez içe aktarma.
  - `siope_accounts` — Hesapları listeleme, paralel model kataloglarını çekme, oturum tazeliğini doğrulama, yeniden adlandırma/etkinleştirme/devre dışı bırakma/silme veya metadata senkronizasyonu tetikleme.
  - `siope_ask` — Tek bir sağlayıcıya (`chat_id` devamı veya yeni/geçici sohbet) sorma ya da birden fazla sağlayıcıyı paralel sorgulama (hedef bazlı hata yalıtımıyla `asyncio.gather`).
  - `siope_chats` — Hesaplar arası sohbet listeleme, SQLite pencerelemeli mesaj geçmişi okuma (`tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`) veya sohbet oluşturma/yeniden adlandırma/dallandırma/taşıma/dışa aktarma/silme.
  - `siope_projects` — Projeleri listeleme (hacimli talimatlar olmadan özet), talimat ve ekleri inceleme ve proje dosyalarını yönetme.
  - `siope_search` — Esnek `limit` ile sohbetler, mesajlar, projeler, artifact'lar ve kaynaklar üzerinde hızlı SQLite araması.
  - `siope_research` — MCP ilerleme bildirimleriyle Deep Research başlatma, durum sorgulama, duraklatma, iptal etme veya bekleme.
  - `siope_files` — Artifact metadata ve bağlantılarını listeleme (satır içi gövdeyi dökmeden), artifact/ek indirme ve sınırlı metin/kod önizleme.
- **Token Verimli Standart JSON:** Boş/null alan budama, `fields` alan seçimi, varsayılan `include_thinking=False` / `include_source_snippets=False` ve yalnızca metadata dönen artifact nesneleri.
- **Katmanlı Politika, Salt Okunur Mod ve Kaynaklar:** Global (`~/.siopechat/config/mcp-{config,policy}.json`) ve çalışma alanı (`.siopechat/{config,policy}.json`) kurallarıyla `accounts`, `projects`, `chats` bazında `deny` / `read-only` / `ephemeral` / `read-write` yetkilendirmesi, katı `--read-only` koruması ve `siope://policy`, `siope://accounts`, `siope://projects/{account_key}`, `siope://chat/{chat_id}/tail`, `siope://downloads` MCP kaynakları.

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

GPL-3.0-only ile lisanslanmıştır. Ayrıntılar için [LICENSE][license] ve [COPYRIGHT][copyright] dosyalarına bakın.

[ci-shield]: https://img.shields.io/github/actions/workflow/status/TahsinCr/siopechat-mcp/ci.yml?branch=main&event=push&label=CI&style=for-the-badge&logo=github&logoColor=white
[pypi-shield]: https://img.shields.io/pypi/v/siopechat-mcp?label=PyPI&style=for-the-badge&logo=pypi&logoColor=white
[python-shield]: https://img.shields.io/badge/Python-3.10%2B-3776AB.svg?style=for-the-badge&logo=python&logoColor=white
[license-shield]: https://img.shields.io/badge/license-GPL--3.0--only-blue.svg?style=for-the-badge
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
