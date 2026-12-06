[English][readme-en] | **Türkçe** | [Русский][readme-ru]

# SiopeChat MCP

[Değişiklik Günlüğü][changelog] · [SiopeChat][siopechat] · [SiopeChat Backend][siopechat-backend]

[SiopeChat][siopechat] için [SiopeChat Backend][siopechat-backend] (`>=1.3.0,<2`) üzerine inşa edilmiş standart ve token verimli **Model Context Protocol (MCP)** sunucusu.

Yapay zeka kodlama ajanlarını ve masaüstü istemcilerini (Antigravity, Claude Code, Cursor, Codex, Gemini CLI) doğrudan yerel WebAI hesaplarınıza (ChatGPT, Claude, Gemini, Grok), sohbet geçmişlerinize, projelerinize ve Deep Research iş akışlarına bağlarken istemci tarafındaki token tüketimini düşük tutar.

> **Not:** Sağlayıcıların web protokolleri önceden haber verilmeksizin değişebilir. Bu proje bağımsızdır; OpenAI, Anthropic, Google veya xAI ile resmi bir bağlantısı yoktur.

## Özellikler

- **Tekrarsız Ortak Çalışma Zamanı:** Doğrudan `SiopeBackend` (`AppPaths.resolve()`) üzerinde çalışır; hesapları, oturumları, L1/L2 SQLite önbelleklerini ve eşzamanlılık kontrollerini SiopeChat ile paylaşır.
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
- **Salt Okunur Mod ve Kaynaklar:** Kalıcı yazmaları engellemek için `--read-only` ile çalıştırma; `siope://accounts` ve `siope://projects/{account_key}` MCP kaynaklarını okuma.

## Kurulum

Python 3.10 veya üzeri gerekir.

```bash
pip install siopechat-mcp
# veya uv ile:
uv tool install siopechat-mcp
```

## MCP İstemci Yapılandırması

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
siopechat-mcp [--transport stdio|streamable-http] [--host 127.0.0.1] [--port 8765] [--data-dir PATH] [--read-only] [--verbose]
```

[readme-en]: README.md
[readme-ru]: README-RU.md
[changelog]: CHANGELOG.md
[siopechat]: https://github.com/TahsinCr/siopechat
[siopechat-backend]: https://github.com/TahsinCr/siopechat-backend
