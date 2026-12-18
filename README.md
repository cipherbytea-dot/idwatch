# idwatch

**Passive BOLA discovery dari traffic HTTP yang di-mirror dari Burp Suite.**

Tidak pernah mengirim request ke target. Tidak pernah eksploitasi. Hanya observasi + pencocokan seed.

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Java](https://img.shields.io/badge/Java-17%2B-orange)
![Burp](https://img.shields.io/badge/Burp-2023.x%2B-red)

---

## Quick Start (3 langkah)

```bash
# 1. Load extension di Burp
#    Burp > Extensions > Add > Java > pilih burp/IdMirror.jar

# 2. Jalankan idwatch (flag --id = seed tercepat, tanpa edit ids.txt)
python3 idwatch.py --scope https://target.com/api --id 1042 --out out/report --tui

# 3. Browse via Burp Proxy → event masuk live di TUI
#    Tekan q → report final di out/report.csv + out/report.xlsx
```

---

## Cara Running di Burp Suite

### 1. Seed ID

Pilih salah satu:

```bash
# Paling cepat: pakai flag --id (bisa diulang)
--id 1042
--id user_id=1042        # label -> placeholder {user_id}
--id 1042 --id 550e8400-e29b-41d4-a716-446655440000

# Atau lewat file (satu ID per baris, hot-reload)
--ids-file ids.txt
```

### 2. Load extension ke Burp

1. Buka Burp Suite (2023.x+, Montoya API).
2. Tab **Extensions** → **Installed** → **Add**.
3. Extension type: **Java**.
4. Pilih `burp/IdMirror.jar` → **Next**.
5. Pastikan **IdMirror** muncul dengan status loaded.

Jika `.jar` gagal load, compile ulang dengan `montoya-api.jar` milik Burp Anda:

```bash
cd burp
javac -cp montoya-api.jar IdMirror.java
jar cf IdMirror.jar IdMirror*.class
```

### 3. Jalankan idwatch

```bash
# Mode TUI (live ingest + tampilan interaktif)
python3 idwatch.py --scope https://target.com --id 1042 --out out/report --tui

# Atau mode CLI biasa (tanpa textual)
python3 idwatch.py --scope https://target.com --id 1042 --out out/report
```

Gunakan `--scope` yang cocok dengan URL target (wajib; default deny).

### 4. Browse lewat Burp

- Arahkan browser/proxy ke Burp (mis. 127.0.0.1:8080).
- Login dan jelajahi fitur yang memakai ID objek Anda (profil, order, dokumen).
- Burp meneruskan traffic → IdMirror POST ke `127.0.0.1:9000/ingest`.
- Di TUI: `1` Endpoints, `2` Coverage, `3` Events, `?` Help.
- Tekan `q` → report ditulis ke `out/report.events.csv`, `out/report.csv`, `out/report.xlsx`.

### 5. Tes cepat tanpa Burp (opsional)

Selagi idwatch hidup, kirim event dummy:

```bash
curl -s -X POST http://127.0.0.1:9000/ingest \
  -H 'Content-Type: application/json' \
  -d '{
    "method":"DELETE",
    "url":"https://target.com/api/users/1042",
    "status":200,
    "resp_len":123,
    "timestamp":"2026-12-17T10:00:00Z",
    "content_type":"application/json",
    "body":"{\"user_id\": 1042}",
    "source":"proxy"
  }'
```

Harus muncul `BOLA-candidate;mismatch-test` di screen Events dan satu group di Endpoints.

### 6. Viewer mode (setelah sesi selesai)

```bash
python3 idwatch.py tui --out out/report
```

Membaca `out/report.events.csv` tanpa ingest server.

---

## Arsitektur

```
Firefox → Burp Suite → Target
             └─ IdMirror.jar (mirror JSON)
                POST 127.0.0.1:9000/ingest → idwatch.py
                   ├── filter scope
                   ├── match seed (path/query/body)
                   ├── group + tag
                   ├── live: BASE.events.csv
                   └── on exit: BASE.csv + BASE.xlsx
```

---

## Instalasi

- **Python 3.11+** (stdlib + `pip install openpyxl` untuk XLSX)
- **TUI (opsional):** `pip install textual`
- **Java 17+** (compile Burp extension)
- **Burp Suite 2023.x+** (Montoya API)
- `montoya-api.jar` dari instalasi Burp

---

## CLI Reference

| Flag | Deskripsi |
|------|-----------|
| `--scope` | **Wajib**, bisa diulang. Domain (`vercel.com`) atau URL prefix (`https://vercel.com/api`) |
| `--id` | Seed tambahan via flag, bisa diulang. Label opsional: `--id user_id=1042` → `{user_id}` |
| `--ids-file` | File seed, satu ID per baris, komentar `#`, hot-reload (default: `ids.txt`) |
| `--out` | Base path output (default: `report`) |
| `--port` | Port ingest (default: 9000) |
| `--max-body` | Max byte body JSON yang di-scan (default: 65536) |
| `--include` / `--exclude` | Regex path filter tambahan (AND dengan scope) |
| `--proxy-only` | Hanya event dari Burp Proxy |
| `--learn` | Reserved (OFF by default) |
| `--tui` | Buka TUI interaktif (butuh `textual`) |

**Subcommand:**
```bash
python3 idwatch.py export --out BASE   # rebuild dari BASE.events.csv
python3 idwatch.py tui --out BASE      # viewer read-only TUI
```

---

## TUI (Terminal UI)

TUI interaktif **read-only**: memantau live traffic, menjelajahi kandidat BOLA, dan
menganalisis coverage seed — tanpa membuka CSV/XLSX dan tanpa request keluar.

```bash
pip install textual

# Mode live: ingest + TUI sekaligus
python3 idwatch.py --scope https://target.com/api --id 1042 --tui

# Mode viewer: baca report yang sudah ada (tanpa ingest)
python3 idwatch.py tui --out out/report
```

**Screens:** `1` Endpoints (tabel grouped per method + detail panel JSON), `2` Coverage
(seed → endpoint unik), `3` Events (live feed), `?` Help.

Tabel Endpoints: `#`, `Method`, `Path`, `Loc`, `Seeds`, `Status` — dikelompokkan per method
(`DELETE → PUT → PATCH → POST → GET → HEAD → lainnya`) dengan header `── METHOD (N) ──`.
Header progress menampilkan `todo=N tested=N vuln=N safe=N skip=N`.

| Key | Aksi |
|-----|------|
| `1` `2` `3` `?` | Pindah screen Endpoints / Coverage / Events / Help |
| `q` / `ctrl+c` | Quit — report final (merge status) ditulis saat exit |
| `r` | Refresh data |
| `↑` `↓` `enter` | Navigasi; `enter` di Endpoints toggle detail, di Coverage expand/collapse |
| `/` | Filter teks (Endpoints / Events) |
| `s` | Cycle sort: method-grouped → priority → hits → method → path |
| `t` / `m` | Cycle filter hint (`all/MT/BULK`) / method |
| `x` | Cycle status baris: `TODO → TESTED → VULN → SAFE → SKIP → TODO` (tulis sidecar segera) |
| `n` | Edit notes baris terpilih (modal input) |
| `u` | Toggle filter "hanya TODO" |
| `c` / `C` | Copy `example_url` / `example_body` (Events: copy event; Coverage: copy semua endpoint seed) |
| `f` | Toggle auto-follow di screen Events |

Detail panel menampilkan `keys:` (nama param query untuk query, `body_keys` untuk body,
`(path)` untuk path, gabungan untuk mixed), `http_status`, tracking `status` + `notes`, dan
`hint:` untuk `mismatch-test` / `bulk` hanya saat berlaku. Tag `BOLA-candidate` tidak ditampilkan.

**Workflow status:** uji manual di Burp Repeater → tandai via `x` → tambah catatan via `n` →
`u` untuk melihat sisa `TODO`. Status disimpan di `BASE.status.csv` dan menempel pada signature
endpoint lintas sesi. Gunakan `--out` yang sama per target agar status terbawa.

Jika `textual` belum terinstall, tool tetap jalan dalam mode CLI biasa dan
mencetak pesan `pip install textual`.

---

## Format Seed

Cara tercepat: flag `--id` (tanpa file).

```bash
--id 1042
--id user_id=1042
--id 550e8400-e29b-41d4-a716-446655440000
```

Alternatif lewat file `ids.txt` (satu ID per baris, komentar `#` diabaikan):

```
# ids.txt
1042              # numerik
ABC123            # alfanumerik
550e8400-e29b...  # UUID
```

Label via `--id label=VALUE` → placeholder `{label}` di template.

---

## File Output

| File | Deskripsi |
|------|-----------|
| `BASE.events.csv` | Live append mentah, satu baris per event yang match (tanpa dedup) |
| `BASE.csv` | Worklist grouped: satu baris per kandidat unik (dedup), termasuk `query_keys`, `http_status`, `status`, `notes` |
| `BASE.xlsx` | Dua sheet: `endpoints` + `coverage` (seed → endpoint unik) |
| `BASE.status.csv` | Sidecar status tracking user: `group_key, status, notes, updated_at` |

Worklist dedup: varian trailing/duplicate slash, urutan param query, case method, dan seed
berbeda pada endpoint sama digabung menjadi satu baris (`sample_ids` berisi semua seed).

---

## Tag

| Tag | Arti |
|-----|------|
| `BOLA-candidate` | Seed match di path/query/body (tetap di CSV/XLSX; tidak ditampilkan di TUI) |
| `mismatch-test` | Seed **sama** muncul di path **DAN** body (test mismatch manual); di TUI hanya hint detail |
| `bulk` | Seed di dalam JSON array; di TUI hanya hint detail |

---

## Urutan Prioritas (hanya untuk sorting report)

`DELETE/PUT/PATCH` > `POST` > `GET/HEAD` > lainnya

---

## Aturan Scope

- **Domain** (`vercel.com`): host exact ATAU subdomain (`*.vercel.com`), semua path/scheme
- **URL Prefix** (`https://vercel.com/api`): scheme+host exact, path prefix `/api` (boundary per segmen)
- **Default deny**: minimal satu `--scope` wajib diisi

Contoh:
```bash
--scope vercel.com                    # domain + subdomain
--scope https://vercel.com/api        # hanya https, host exact, path /api*
--scope vercel.com --scope https://api.other.com/v1  # union (OR)
```

---

## Build Burp Extension

```bash
cd burp
javac --release 17 -cp montoya-api.jar IdMirror.java
jar cf IdMirror.jar IdMirror*.class META-INF/services/burp.api.montoya.BurpExtension
# Load IdMirror.jar di Burp Extender
```

**Non-blocking**: worker thread + timeout 2 detik + discard policy. Browsing **tidak pernah stall**.

> **Penting:** `--release 17` menghasilkan class file versi 61 (Java 17), cocok dengan `montoya-api.jar`. Tanpa itu, JDK 21+ menghasilkan versi 65 yang bisa ditolak Burp dengan error `Extension class is not a recognized type`. File `META-INF/services/burp.api.montoya.BurpExtension` (isi: `IdMirror`) juga disertakan di JAR.
```bash
cd burp
javac -cp montoya-api.jar IdMirror.java
jar cf IdMirror.jar IdMirror*.class
# Load IdMirror.jar di Burp Extender
```

**Non-blocking**: worker thread + timeout 2 detik + discard policy. Browsing **tidak pernah stall**.

---

## Keamanan & Batasan

- **Zero outbound requests** — tool tidak pernah kontak target
- **Passive only** — tidak handle auth, rate-limit, exploit
- **BOLA only** — tidak ada BFLA, heuristik role/admin
- **Localhost only** — ingest bind `127.0.0.1` saja
- **Drop-before-store** — out-of-scope / tidak ada seed **tidak pernah** ditulis ke disk

---

## Troubleshooting

| Masalah | Solusi |
|---------|--------|
| `openpyxl not installed` | XLSX dilewati, CSV tetap jalan. `pip install openpyxl` untuk XLSX |
| `TUI requires 'textual'` | `pip install textual`. Tanpa itu tool fallback ke mode CLI biasa |
| `IdMirror.jar` tidak load | Pastikan Burp 2023.x+ (Montoya API); compile ulang dengan jar Burp Anda |
| Tidak ada event | Cek `--scope` match target, seed ada di `--id`/`ids.txt`, Burp Proxy intercept ON |
| Port 9000 bentrok | `IdMirror.java` hardcode `9000`; ubah `INGEST_URL` lalu recompile, atau bebaskan port 9000 |

---

## Disclaimer

**Hanya untuk testing yang diotorisasi.** User bertanggung jawab penuh atas compliance scope.
