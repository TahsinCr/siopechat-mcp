[![CI][ci-shield]][ci-url]
[![PyPI][pypi-shield]][pypi-url]
[![Python 3.10+][python-shield]][python-url]
[![GPL-3.0-only][license-shield]][license]
[![Sponsor][sponsor-shield]][sponsor-url]

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-tahsincr-siopechat-mcp-93b9edda/badge.svg)](https://www.tensorblock.co/mcp/servers/github-tahsincr-siopechat-mcp-93b9edda)

[English][readme-en] | **Türkçe** | [Русский][readme-ru]

# SiopeChat MCP

[Depo][repository] · [Değişiklikler][changelog] · [Son sürüm][releases] · [SiopeChat][siopechat] · [SiopeChat Backend][siopechat-backend] · [GPL-3.0 Lisansı][license]

**Antigravity, Claude Code, Cursor ve Codex’i yerel ChatGPT, Gemini, Claude ve Grok web oturumlarınıza doğrudan bağlayın.**

Kodlama ajanlarınıza mevcut WebAI hesaplarınıza, sohbet geçmişlerinize, projelerinize ve Deep Research akışlarınıza politika denetimli ve doğrudan erişim kazandırın — [SiopeChat][siopechat] ile aynı yerel SQLite arşivini paylaşırken istemcinin token tüketimini en düşük seviyede tutun.

![SiopeChat MCP ile SiopeChat ve Claude Code arasında canlı eşitleme](assets/mcp-side-by-side-sync.gif)

> **Kapsam notu:** SiopeChat MCP, web sohbet oturumları için bağımsız bir Model Context Protocol (MCP) sunucusudur. Mevcut tarayıcı oturumlarınızı kullanır; **resmî geliştirici API anahtarı gerektirmez**. Kullanılabilen modeller, özellikler ve kullanım sınırları ilgili web AI aboneliğinize ve hesap düzeyinize göre değişiklik gösterir. Sağlayıcı web protokolleri önceden haber verilmeksizin değişebilir; bu proje OpenAI, Anthropic, Google veya xAI ile ilişkili değildir.
>
> **Sağlayıcı ve kota notu:** ChatGPT ve Claude birleşik (work-mode) kotasından tüketir ve hesap kullanım sınırlarını paylaşır; Gemini’nin ayrı bir web kotası vardır. Geçici bir ChatGPT istisnası olarak `-wm` modelleri geçici ve yalnızca proje belleği sohbetlerinde kullanılamaz; kotadan tasarruf etmek için `instant` chatmode modellerini (ör. `gpt-6-2-instant`) tercih edin.

> **Gemini notu:** Google, Gemini'nin yeni web akışında bot kontrollerini sıkılaştırdı. SiopeChat arka planda gizli tarayıcı çalıştırmadığı ve bu kontrolleri aşmaya çalışmadığı için altta oturmuş eski doğrudan web yöntemini kullanır. Geçici Gemini sohbetleri genelde hızlıdır; kayıtlı sohbetler ve devam mesajları zaman zaman tarayıcıdan daha yavaş dönebilir veya oturum yenileme (ör. `code=1097` sonrası) gerektirebilir.

[Öne Çıkan Özellikler][features] · [SiopeChat Ailesi][ecosystem] · [Kurulum][install] · [Güncelleme][updates] · [Hızlı Başlangıç][quickstart] · [MCP Araçları ve Kaynakları][tools] · [Erişim Politikası][policy] · [Teknik Mimari][architecture] · [Bağımlılıklar][dependencies]

---

## Öne Çıkan Özellikler

### Tekrarsız Ortak Çalışma Zamanı ve Sınırsız Çoklu Hesap

Doğrudan [SiopeChat Backend][siopechat-backend] üzerine kurulu olan `siopechat-mcp`, [SiopeChat][siopechat] terminal çalışma alanıyla birebir aynı yerel durumu paylaşır; böylece kodlama ajanlarınız ve terminaliniz her an eşzamanlı kalır.

- **Tek yerel doğruluk kaynağı:** Birebir aynı `siopechat.sqlite3` veritabanını (SQLite `WAL`), tarayıcı oturumlarını, L1/L2 önbelleklerini ve proje kataloğunu kullanır; çift kopya veya ek eşitleme gerekmez.
- **Sınırsız çoklu hesap desteği:** Farklı sağlayıcılardan (ChatGPT, Gemini, Claude, Grok) veya aynı sağlayıcıdan dilediğiniz kadar hesabı terminalde bir kez bağlamanız ya da doğrudan `siope_auth` ile eklemeniz yeterlidir.
- **Doğal araçlar arası süreklilik:** SiopeChat’te açık bir sohbetin son turlarını kodlama ajanınıza okutun veya konuşmayı ajan üzerinden sürdürün; güncellemeler her iki tarafta canlı olarak görünür.

---

### Paralel Çoklu Sağlayıcı Yayılımı (Fan-Out) ve Arka Plan Görevleri

API anahtarı kullanmadan, sekme değiştirmeden ve ajan akışınızı kilitlemeden tek bir modele soru sorun veya aynı istemi birden fazla sağlayıcıya aynı anda yönlendirin.

![Claude Code içinde siope_ask ile paralel çoklu sağlayıcı yayılımı](assets/mcp-parallel-fanout.gif)

- **Tekil hedef veya paralel yayılım (`siope_ask`):** Mevcut bir `chat_id` sohbetini sürdürün, yeni bir sohbet açın ya da tek bir soruyu aynı anda ChatGPT, Claude, Gemini ve Grok’a göndererek mimari yaklaşımları yan yana kıyaslayın.
- **Geçici inceleme sohbetleri:** Yerel sohbet arşivinizi kirletmeden hızlı ikinci görüş almak için `temporary=True` ile geçici sorgular çalıştırın.
- **Bloklamayan arka plan yürütümü:** Uzun süren sorguları ve Deep Research görevlerini asenkron yönetin (`background=True`, `wait_seconds`, `status`, `collect`, `cancel`); hesap başına en fazla **2 eşzamanlı aktif sohbet** sınırı uygulanırken **farklı hesaplar arasında küresel sınır yoktur**.

---

### Katmanlı Erişim Kontrolü (Fail-Closed Güvenlik)

Kişisel sohbetlerinizi gizli, çalışma projelerinizi güvende tutun; kodlama ajanlarının aşamayacağı açık ve denetlenebilir güvenlik sınırları tanımlayın.

![SiopeChat MCP katmanlı erişim politikası ve fail-closed güvenlik denetimi](assets/mcp-policy-guardrails.gif)

- **Yapılandırmadan ayrılmış güvenlik katmanı:** Varsayılan tercihleri (`config.json`) güvenlik kurallarından (`policy.json`) ayırır; küresel (`~/.siopechat/config/`) ve proje bazlı (`.siopechat/`) iki katmanda işler.
- **İnce taneli izin düzeyleri:** Hesap, proje veya tekil sohbet bazında `deny`, `read-only`, `ephemeral` veya `read-write` izinleri uygulayın; engellenen hesaplar tamamen gizlenir, izinsiz yazma veya silme girişimleri yapılandırılmış `policy_denied` hatasıyla durdurulur.
- **Tek yönlü fail-closed güvence:** Proje dosyaları küresel izinleri yalnızca sıkılaştırabilir, asla genişletemez; hiçbir MCP aracı ayar veya politika dosyalarını değiştiremez ve etkin kurallar `siopechat-mcp policy` ile anında denetlenebilir.

---

### Token-Verimli Standart JSON Çıktıları

Kodlama ajanlarının bağlam penceresini yormadan hızlı ve öngörülebilir yanıtlar döndürmek için tasarlanmıştır:

- **En az yükle serileştirme:** Otomatik boş/null alan temizleme ve hariç tutulan blokların serileştirilmesini tamamen atlayan `fields` projeksiyonu.
- **Tutumlu varsayılanlar:** Ayrıntılı düşünme adımları ve web alıntılarının yalnızca gerektiğinde getirilmesi için varsayılan `include_thinking=False` ve `include_source_snippets=False`.
- **SQLite pencereli okuma ve meta veri artifact’ları:** Sohbet geçmişinden yalnızca ihtiyaç duyulan aralığı çekin (`tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`) ve üretilen artifact’ları satır içi ikili veri dökmeden yalnızca meta verileriyle inceleyin.

---

## SiopeChat Ailesi

SiopeChat MCP, aynı yerel veritabanını, hesap oturumlarını ve proje yapısını paylaşan modüler ekosistemin parçasıdır:

| Bileşen | Rolü | Durum / Ne Zaman Kullanılır? |
| --- | --- | --- |
| **SiopeChat Desktop** | Yerel masaüstü uygulaması | *Gelecekte* — ortak backend ile çalışan grafik arayüz |
| **SiopeChat Mobile** | Mobil uygulama (iOS / Android) | *Gelecekte* — isteğe bağlı sunucu eşitlemeli mobil istemci |
| **[SiopeChat][siopechat]** | Bölünmüş panelli Textual terminal çalışma alanı | Günlük çoklu model sohbeti, karşılaştırma, proje yönetimi ve araştırma için |
| **[SiopeChat MCP][repository]** *(bu depo)* | Standart, token-verimli Model Context Protocol (MCP) sunucusu | Antigravity, Claude Code, Cursor veya Codex gibi kodlama ajanlarına yerel SiopeChat hesaplarınızı, sohbet geçmişinizi, projelerinizi ve Deep Research akışlarınızı bağlamak için |
| **SiopeChat Bridge** | Dış mesajlaşma entegrasyonları (Telegram, Discord, `ntfy`) | *Gelecekte* — uzaktan sohbet ve zamanlanmış bildirim köprüsü |
| **SiopeChat Server** | Çok cihazlı sunucu sarmalayıcı (Docker / HTTP + WebSocket) | *Gelecekte* — güvenli uzak erişim ve cihazlar arası eşitleme |
| **[SiopeChat Backend][siopechat-backend]** | Ortak backend motoru ve SDK’lar | Kendi arayüzünü, otomasyonunu veya botunu SiopeChat altyapısıyla geliştirmek için |

Üç bileşen de ortak `siopechat.sqlite3` yerel deposunu ve oturum yapılandırmasını kullanır; terminalde bağladığınız bir hesaba MCP sunucusu üzerinden anında erişebilir, MCP üzerinden eklediğiniz hesabı terminalde doğrudan kullanabilirsiniz.

---

## Kurulum

**Python 3.10+** gerekir.

### PyPI (`uv`, `pipx` veya `pip`) — Linux / macOS / Windows

```sh
# uv ile (önerilen):
uv tool install siopechat-mcp

# veya kurmadan doğrudan çalıştırın:
uvx siopechat-mcp --help

# veya pipx ile:
pipx install siopechat-mcp

# veya doğrudan pip ile:
python -m pip install -U siopechat-mcp
```

### Homebrew (macOS ve Linux)

```sh
brew install TahsinCr/tap/siopechat-mcp
```

<details>
<summary><strong>Kaynak koddan kurulum, Windows (Winget / MSI) veya Arch Linux (PKGBUILD)</strong></summary>

**Kaynak koddan (`uv` ile):**

```sh
git clone https://github.com/TahsinCr/siopechat-mcp.git
cd siopechat-mcp
uv sync
uv run siopechat-mcp --help
```

- **Windows (Winget / `.msi`):** Bildirim ve WiX şablonları [`winget.yaml`](winget.yaml) ve [`siopechat-mcp.wxs`](siopechat-mcp.wxs) dosyalarında tutulmaktadır (`winget install TahsinCr.SiopeChatMCP` — sonraki sürümler için planlanmaktadır).
- **Arch Linux (AUR):** Paketleme şablonu depo kökündeki [`PKGBUILD`](PKGBUILD) dosyasındadır.

</details>

---

## Güncelleme

Kurulu sürümünüzü istediğiniz zaman `siopechat-mcp --version` ile kontrol edebilir, kurulum yaptığınız paket yöneticisiyle güncelleyebilirsiniz:

- **`uv tool` / `pipx` / `pip`:** `uv tool upgrade siopechat-mcp`, `pipx upgrade siopechat-mcp` veya `python -m pip install -U siopechat-mcp` *(`uvx` ile çalıştırıyorsanız `uvx --refresh siopechat-mcp`)*.
- **Homebrew (macOS ve Linux):** `brew upgrade siopechat-mcp`
- **Windows (`winget` / `.msi`):** `winget upgrade TahsinCr.SiopeChatMCP` ya da [Son sürüm][releases] sayfasından güncel `.msi` paketini kurun.

---

## Hızlı Başlangıç

### `stdio` (Antigravity / Claude Code / Cursor / Codex)

`siopechat` sunucusunu kullandığınız ajanın MCP yapılandırma dosyasına ekleyin:

- **Antigravity:** `~/.gemini/config/mcp_config.json` *(macOS/Linux)* veya `%USERPROFILE%\.gemini\config\mcp_config.json` *(Windows)*
- **Claude Code:** `~/.claude.json` *(macOS/Linux)*, `%USERPROFILE%\.claude.json` *(Windows)* ya da `<proje>/.mcp.json` — veya `claude mcp add siopechat -- siopechat-mcp` komutunu çalıştırın
- **Cursor:** `~/.cursor/mcp.json` *(macOS/Linux)*, `%USERPROFILE%\.cursor\mcp.json` *(Windows)* ya da `<proje>/.cursor/mcp.json`
- **Codex:** `~/.codex/config.toml` *(macOS/Linux)*, `%USERPROFILE%\.codex\config.toml` *(Windows)* ya da `<proje>/.codex/config.toml` *(TOML formatında `[mcp_servers.siopechat]` altında `command = "siopechat-mcp"`, veya `codex mcp add siopechat -- siopechat-mcp`)*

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

Katı salt-okunur mod veya belirli bir çalışma alanı / politika modu sabitlemek için:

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

---

## MCP Araçları ve Kaynakları

### 8 Standart MCP Aracı (`ToolAnnotations` Destekli)

| Araç | Yetenekler |
| --- | --- |
| **`siope_auth`** | Varsayılan tarayıcı çerezlerinden otomatik aktarım, geçici profille etkileşimli CDP girişi (Windows `v20` şifrelemesi için `mode="login"`) veya manuel JSON çerez ekleme |
| **`siope_accounts`** | Hesap listeleme, paralel model kataloğu çekme, varsayılan `model`/`effort` tercihlerini kaydetme, oturum tazeliği doğrulama, yeniden adlandırma/etkinleştirme/devre dışı bırakma/silme veya meta veri eşitleme |
| **`siope_ask`** | Tek sağlayıcıya sorma (`chat_id` devamı veya yeni/geçici sohbet), birden fazla hesap/sağlayıcıya paralel yayılım, arka planda çalıştırma (`background=True` / `wait_seconds`) veya mesaj `edit`/`retry`/`cancel` |
| **`siope_chats`** | Hesaplar arası sohbet listeleme, SQLite pencereli mesaj geçmişi okuma (tek `chat_id` veya paralel `chat_ids`; `tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`) ve sohbet oluşturma/adlandırma/dallandırma/taşıma/dışa aktarma/silme |
| **`siope_projects`** | Proje listeleme (uzun talimatları dökmeden özet hâlde), talimat/ek dosya inceleme ve proje dosyalarını yönetme |
| **`siope_search`** | Esnek `limit` ile sohbetlerde, mesajlarda, projelerde, artifact’larda ve kaynaklarda hızlı SQLite araması |
| **`siope_research`** | MCP ilerleme bildirimleriyle Deep Research başlatma, durum izleme, duraklatma, iptal etme veya tamamlama bekleme |
| **`siope_files`** | Satır içi gövde dökmeden artifact meta verisi ve bağlantıları listeleme, artifact/ek indirme ve sınırlı metin/kod önizlemesi okuma |

### 5 Salt-Okunur MCP Kaynağı (Politika Filtreli)

- `siope://policy` — Birleştirilmiş etkin erişim politikası ve aktif çalışma alanı tanıları
- `siope://accounts` — Etkin ve izin verilen hesaplar
- `siope://projects/{account_key}` — Belirli bir hesap için etkin politika altında görünen projeler
- `siope://chat/{chat_id}/tail` — İzin verilen sohbetin son mesajları
- `siope://downloads` — Politikaya göre filtrelenmiş yerel artifact ve dosya indirmeleri

---

## Yapılandırma ve Erişim Politikası

`siopechat-mcp`, **varsayılan tercihleri** (`config.json`) ile **güvenlik kurallarını** (`policy.json`) tüm projelerde ortak küresel katman ve depo bazlı çalışma alanı katmanı olarak ayırır:

| Kapsam | Yapılandırma ve Politika Dosyaları | Oluşturma Komutu |
| --- | --- | --- |
| **Küresel (Global)** | `~/.siopechat/config/mcp-config.json`<br>`~/.siopechat/config/mcp-policy.json` | `siopechat-mcp init --global` |
| **Çalışma Alanı** | `<proje>/.siopechat/config.json`<br>`<proje>/.siopechat/policy.json` | `siopechat-mcp init` |

> **Çalışma alanı bulma sırası:** `--workspace PATH` bayrağı → istemciden gelen MCP `roots/list` → `cwd`’den yukarı doğru `.siopechat/` araması (`~/.siopechat` açıkça atlanır).

### Erişim Modları

| Mod | Listeleme / Okuma / Arama | Geçici Sorgu (`temporary=True`) | Yazma / Düzenleme / Auth / İndirme |
| --- | :---: | :---: | :---: |
| `deny` | Engelli | Engelli | Engelli |
| `read-only` | İzinli | Engelli | Engelli |
| `ephemeral` | İzinli | İzinli | Engelli |
| `read-write` | İzinli | İzinli | İzinli |

> Engellenen çağrılar yapılandırılmış `policy_denied` hatası döndürür; `--read-only` bayrağı küresel olarak `read-only` modunu zorlar. `"deny"` olarak işaretlenen hesap, proje veya sohbetler `default` değerinden bağımsız olarak listeleme, arama ve kaynak çıktılarından da gizlenir.

### Güvenlik Değişmezleri

1. **Tek Yönlü Daraltma (Yetki Yükseltilemez):** Etkin izin `min(cli_cap, global_policy, local_policy)` olarak hesaplanır. Yerel `<proje>/.siopechat/policy.json` erişimi daha da kısıtlayabilir (ör. `"default": "read-only"` yapıp tek bir `project_id`’ye izin vermek), ancak küresel veya `--read-only` sınırlarını **asla** gevşetemez.
2. **Kapsam Önceliği:** Her katman içinde `chat_id` → `project_id` → `account_key` → `default` sırası izlenir. Üst kapsamdaki (`account_key` veya `project_id`) açık bir `"deny"` kuralı alt kapsamla aşılamaz.
3. **Fail-Closed ve Yapay Zekâ Tarafından Değiştirilemez:** Bozuk JSON veya geçersiz mod adları güvenli biçimde `"deny"` olarak kapanır ve `siope://policy` içinde `error` alanı bildirir. Hiçbir MCP aracı ayar veya politika dosyalarına yazamaz.
4. **Yalnızca Küresel `data_dir`:** Yerel `config.json` dosyası `default_account`, `default_provider`, `default_model`, `default_effort`, `tool_timeout` ve `include_thinking` değerlerini geçersiz kılabilir; `data_dir` yalnızca küresel `mcp-config.json` içinden okunur.

### Örnek Çalışma Alanı Dosyaları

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

Birleştirilmiş etkin politikayı ve varsayılanları istediğiniz zaman inceleyin:

```sh
siopechat-mcp policy --workspace /proje/yolu
```

---

## Teknik Mimari, Eşzamanlılık ve Geliştirme

### Çoklu Proje ve Çoklu Ajan Eşzamanlılığı

- **Birden Fazla `stdio` Süreci (Ayrı IDE Pencereleri / Ajanlar):** Her ajan kendi çalışma alanındaki `.siopechat/` ayar ve politikasıyla ayrı bir `siopechat-mcp` süreci başlatırken `~/.siopechat/data/siopechat.sqlite3` veritabanını SQLite `WAL` (`busy_timeout=5000`) üzerinden güvenle paylaşır.
- **Paylaşımlı `streamable-http` / Çoklu Kök Oturumları:** `PolicyManager`, her MCP oturumu için çalışma alanı köklerini çözer (`WeakKeyDictionary` ile `roots/list` önbelleği) ve `config.json` / `policy.json` değişikliklerini `(mtime_ns, size)` imzasıyla sunucuyu yeniden başlatmadan sıcak yükler.
- **Hesap Başına Aktif Sohbet Eşzamanlılığı (`<= 2`):** Her hesap en fazla **2 eşzamanlı aktif sohbet** (referans sayımlı hesap başına `asyncio.Semaphore(2)`, 2’nin üzeri otomatik sıraya alınır) uygular; **farklı hesaplar arasında küresel sınır yoktur**. Uzun işlemler `background=True` ve `wait_seconds` ile (`status`, `collect`, `cancel`) devredilebilir.

### Geliştirme

```sh
ruff check src tests
ruff format --check src tests
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## Bağımlılıklar

SiopeChat MCP katmanlı bir mimariyle geliştirilmiştir:

- **[SiopeChat Backend][siopechat-backend]** — Saf `asyncio` uygulama servisleri, SQLite `WAL` arşivi, L1/L2 önbellekleme, işletim sistemi dizin yönetimi ve WebAI orkestrasyonu
  - **[WebAI Provider][webai-provider]** — ChatGPT, Gemini, Claude ve Grok web oturumları için bağımsız Python istemcileri, tarayıcı çerez ve CDP oturum aktarımı
  - **Flow Ailesi** — [FlowCoord][flowcoord] *(eşzamanlılık, dayanıklılık, zamanlama ve kaynak sahipliği)*, [FlowEvent][flowevent] *(süreç içi olay dağıtımı)* ve [FlowPipeline][flowpipeline] *(senkron/asenkron veri ve akış boru hatları)*
- **[MCP Python SDK][mcp-repo]** — Resmî `MCPServer` protokol uygulaması (`stdio` ve `streamable-http`)
- **[orjson][orjson-repo]** — Kompakt ve token-verimli araç yanıtları için yüksek hızlı JSON serileştirme

GPL-3.0-only lisansı altında yayımlanmıştır. Ayrıntılar için [LICENSE][license] ve [COPYRIGHT][copyright] dosyalarına bakın.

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
[webai-provider]: https://github.com/TahsinCr/webai-provider
[flowcoord]: https://github.com/TahsinCr/python-flowcoord
[flowevent]: https://github.com/TahsinCr/python-flowevent
[flowpipeline]: https://github.com/TahsinCr/python-flowpipeline
[license]: LICENSE
[copyright]: COPYRIGHT
[mcp-repo]: https://github.com/modelcontextprotocol/python-sdk
[orjson-repo]: https://github.com/ijl/orjson
[features]: #öne-çıkan-özellikler
[ecosystem]: #siopechat-ailesi
[install]: #kurulum
[updates]: #güncelleme
[quickstart]: #hızlı-başlangıç
[tools]: #mcp-araçları-ve-kaynakları
[policy]: #yapılandırma-ve-erişim-politikası
[architecture]: #teknik-mimari-eşzamanlılık-ve-geliştirme
[dependencies]: #bağımlılıklar
