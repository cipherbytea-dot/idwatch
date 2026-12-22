# idwatch

**Passive BOLA discovery dari traffic HTTP yang di-mirror dari Burp Suite.**

`idwatch` core tidak pernah mengirim request ke target. Tidak pernah eksploitasi. Hanya
observasi + pencocokan seed. Verifikasi aktif ada di tool terpisah `autorize/` dan hanya
berjalan saat dijalankan manual oleh user.

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Java](https://img.shields.io/badge/Java-17%2B-orange)
![Burp](https://img.shields.io/badge/Burp-2023.x%2B-red)

---

## Quick Start

Dua cara menjalankan:

### Opsi A: Manual (fleksibel)
```bash
# 1. Load extension di Burp (IdMirror.jar sudah tersedia di repo)
#    Burp > Extensions > Add > Java > pilih burp/IdMirror.jar

# 2. Jalankan idwatch
python3 idwatch.py --scope https://target.com/api --id 1042 --out out/report --tui

# 3. Browse via Burp Proxy → event masuk live di TUI (body response ikut ter-capture)
#    Tekan q → report final: out/report.events.csv, out/report.csv, out/report.xlsx
```

### Opsi B: Otomatis via `script.sh` (direkomendasikan untuk hunting rutin)
```bash
# Sesi pertama
./script.sh start --scope https://target.com/api

# Sesi berikutnya (resume otomatis)
./script.sh
# atau target lain:
./script.sh start --name target2 --scope https://target2.com/api
```

---

## Cara Running di Burp Suite

### 1. Seed ID

Pilih salah satu:

```bash
# Paling cepat: pakai flag --id (bisa diulang)
--id 1042
--id user_id=1042        # label -> placeholder {user_id}
--id d=1042              # dedup-off: beda body JSON = baris worklist terpisah
--id 1042 --id 550e8400-e29b-41d4-a716-446655440000

# Atau lewat file (satu ID per baris, hot-reload)
--ids-file ids.txt
```

File seed juga mendukung sintaks `label=nilai`:

```
# ids.txt
1042
user_id=1042             # placeholder {user_id}
d=1042                   # dedup-off: beda body JSON = baris terpisah
550e8400-e29b-41d4-a716-446655440000
```

### 2. Load extension ke Burp

1. Buka Burp Suite (2023.x+, Montoya API).
2. Tab **Extensions** → **Installed** → **Add**.
3. Extension type: **Java**.
4. Pilih `burp/IdMirror.jar` → **Next**.
5. Pastikan **IdMirror** muncul dengan status loaded.

Jika `.jar` gagal load, compile ulang dengan `montoya-api.jar` milik Burp Anda (lihat
[Build Burp Extension](#build-burp-extension)).

### 3. Jalankan idwatch

```bash
# Mode TUI (live ingest + tampilan interaktif)
python3 idwatch.py --scope https://target.com --id 1042 --out out/report --tui

# Atau mode CLI biasa (tanpa textual)
python3 idwatch.py --scope https://target.com --id 1042 --out out/report
```

Gunakan `--scope` yang cocok dengan URL target. Scope juga bisa disimpan di `BASE.scope.txt`
(mis. lewat TUI key `o`). Minimal satu scope aktif harus ada dari `--scope` atau
`BASE.scope.txt`; jika keduanya kosong, tool menolak jalan (default deny).

### 4. Browse lewat Burp

- Arahkan browser/proxy ke Burp (mis. 127.0.0.1:8080).
- Login dan jelajahi fitur yang memakai ID objek Anda (profil, order, dokumen).
- Burp meneruskan traffic → IdMirror POST ke `127.0.0.1:9000/ingest`.
- Di TUI: `1` Endpoints, `2` Coverage, `3` Events, `4` Sitemap, `5` Compare, `?` Help.
- Tekan `i` untuk menambah seed baru, `d` untuk seed dedup-off (beda body JSON
  tidak digabung), `o` untuk mengelola scope aktif.
- Tekan `q` → report ditulis ke `out/report.events.csv`, `out/report.csv`,
  `out/report.xlsx`, `out/report.sitemap.csv`.

### 5. Tes cepat tanpa Burp (opsional)

Selagi idwatch hidup, kirim event dummy:

```bash
curl -s -X POST http://127.0.0.1:9000/ingest \
  -H 'Content-Type: application/json' \
  -d '{
    "method":"DELETE",
    "url":"https://target.com/api/users/1042",
    "status":200,
    "resp_len":1200,
    "resp_content_type":"application/json",
    "resp_body":"{\"order_id\":1042}",
    "timestamp":"2026-12-17T10:00:00Z",
    "content_type":"application/json",
    "body":"{\"user_id\": 1042}",
    "raw_request":"DELETE /api/users/1042 HTTP/2\r\nHost: target.com\r\nContent-Type: application/json\r\n\r\n{\"user_id\": 1042}",
    "source":"proxy"
  }'
```

Event dengan `resp_len < 700` di-drop sebelum matching dan tidak ditulis ke file.
Harus muncul `BOLA-candidate;mismatch-test` di screen Events dan satu group di Endpoints.

### 6. Viewer mode (setelah sesi selesai)

```bash
python3 idwatch.py tui --out out/report [--ids-file ids.txt]
```

Membaca `out/report.events.csv`, `out/report.status.csv`, dan `out/report.scope.txt` tanpa
ingest server. Edit status/notes/seed/scope persisten; edit seed/scope dari viewer berlaku
untuk sesi live berikutnya.

---

## Script Sesi Otomatis (`script.sh`)

Wrapper Bash untuk memulai dan melanjutkan sesi per target tanpa mengetik ulang flag.
Script hanya membungkus `idwatch.py`; tidak mengubah logika core dan tidak pernah mengirim
request ke target.

```bash
# Sesi 1: nama sesi otomatis dari host scope -> out/api.alpha.com/report
./script.sh start --scope https://api.alpha.com

# Sesi 2 dan seterusnya: lanjutkan sesi terakhir (default TUI)
./script.sh

# Target lain: folder sesi terpisah, tidak saling menimpa
./script.sh start --name beta --scope https://api.beta.com

# Daftar sesi, resume target tertentu, atau mode CLI tanpa TUI
./script.sh list
./script.sh resume beta
./script.sh --name beta
./script.sh --no-tui
./script.sh --help
```

Perilaku script:
- `start` menyimpan scope ke `BASE.scope.txt` milik target, menyimpan opsi non-scope ke
  `BASE.session.args`, dan mencatat sesi terakhir di `out/.last_session`.
- Base default tiap target: `out/<nama>/report`; `--out BASE` bisa dipakai untuk override.
  Registry sesi ada di `out/.sessions/` (semua di dalam `out/` yang di-ignore Git).
- Nama sesi otomatis diambil dari host scope pertama (mis. `https://api.alpha.com` →
  `api.alpha.com`). Gunakan `--name NAMA` untuk nama khusus.
- Target berbeda otomatis memakai folder berbeda untuk `events`, `status`, `scope`, `sitemap`,
  dan `xlsx`; tidak ada file target yang saling menimpa.
- Jika nama/base sudah dipakai dengan scope berbeda, script menolak menimpa. Gunakan
  `--name`/`--out` lain, atau hapus file scope/sesi lama jika memang ingin reset.
- `start` ulang dengan nama dan scope sama memperbarui konfigurasi sesi; events, worklist,
  status, dan sitemap target tersebut tetap kumulatif.
- Seed dibaca dari `--ids-file` (default `<folder target>/ids.txt`, dibuat otomatis saat
  `start`) atau hasil tambah `i` di TUI; scope ditambah/diedit/dihapus lewat `o` mengubah
  `BASE.scope.txt` target itu dan ikut persisten.
- `--ids-file` boleh override path (`--ids-file out/beta/ids.txt`); script tidak menimpa
  isi file seed yang sudah ada.
- `profiles.yaml` (kredensial attacker, dibaca autorize) juga per target
  (`<folder target>/profiles.yaml`) dan dibuat otomatis saat `start`; override lewat
  `--profiles-file PATH`.
- `--no-tui` menjalankan mode CLI biasa untuk sesi itu tanpa mengubah konfigurasi tersimpan.

Opsi `start`: `--scope VALUE` (boleh diulang), `--name NAMA`, `--out BASE`, `--ids-file PATH`,
`--profiles-file PATH`, `--id [label=]VALUE`, `--include REGEX`, `--exclude REGEX`,
`--port PORT`, `--max-body BYTES`, `--max-resp-body BYTES`, `--proxy-only`, `--learn`,
`--no-tui`. Opsi lain di luar daftar ini ditolak dengan pesan error.

---

## Arsitektur

```
Firefox → Burp Suite → Target
             └─ IdMirror.jar (mirror JSON)
                POST 127.0.0.1:9000/ingest → idwatch.py
                   ├── ScopeStore (union --scope + BASE.scope.txt)
                   ├── match seed (path/query/body)
                   ├── group + tag + merge status sidecar
                   ├── live: BASE.events.csv
                   └── on exit/export: BASE.csv + BASE.xlsx + BASE.sitemap.csv
```

---

## Instalasi

- **Python 3.11+** (stdlib + `pip install openpyxl` untuk XLSX)
- **TUI (opsional):** `pip install textual pyyaml`
- **Java 17+** (compile Burp extension)
- **Burp Suite 2023.x+** (Montoya API)
- `montoya-api.jar` dari instalasi Burp (tidak disertakan di repo)

---

## CLI Reference

| Flag | Deskripsi |
|------|-----------|
| `--scope` | Bisa diulang (OR). Domain (`vercel.com`) atau URL prefix (`https://vercel.com/api`). Di-union dengan `BASE.scope.txt` saat startup |
| `--id` | Seed tambahan via flag, bisa diulang. Label opsional: `--id user_id=1042` → `{user_id}` |
| `--ids-file` | File seed, satu ID per baris (opsional `label=nilai`), komentar `#`, hot-reload (default: `ids.txt` di folder `--out`) |
| `--profiles-file` | File profil kredensial attacker untuk autorize (default: `profiles.yaml` di folder `--out`) |
| `--out` | Base path output (default: `report`) → `BASE.events.csv`, `BASE.csv`, `BASE.xlsx`, `BASE.sitemap.csv` |
| `--port` | Port ingest (default: 9000) |
| `--max-body` | Max byte body JSON yang di-scan (default: 65536) |
| `--max-resp-body` | Max byte response body yang disimpan di event/archive (default: 65536; `0` = kosongkan) |
| `--include` / `--exclude` | Regex path filter tambahan (AND dengan scope) |
| `--proxy-only` | Hanya event dari Burp Proxy |
| `--learn` | Reserved (OFF by default) |
| `--tui` | Buka TUI interaktif (butuh `textual`) |

**Subcommand:**
```bash
python3 idwatch.py export --out BASE                   # rebuild BASE.csv + BASE.xlsx + BASE.sitemap.csv
python3 idwatch.py tui --out BASE [--ids-file PATH]    # viewer TUI atas report yang sudah ada
```

---

## TUI (Terminal UI)

TUI interaktif **pasif**: memantau live traffic, menjelajahi kandidat BOLA, dan menganalisis
coverage seed — tanpa membuka CSV/XLSX dan tanpa request keluar. User boleh mengubah data
user (status/notes, seed, scope) dan semua perubahan persisten.

```bash
pip install textual pyyaml

# Mode live: ingest + TUI sekaligus
python3 idwatch.py --scope https://target.com/api --id 1042 --tui

# Mode viewer: baca report yang sudah ada (tanpa ingest)
python3 idwatch.py tui --out out/report --ids-file ids.txt
```

**Screens:** `1` Endpoints (tabel grouped per status + detail panel JSON), `2` Coverage
(seed → endpoint unik), `3` Events (live feed), `4` Sitemap (pohon kandidat dari worklist),
`5` Compare (side-by-side baseline vs attacker untuk findings autorize), `?` Help.

Header menampilkan `mode`, `seeds`, `events`, `groups`, `scope`, dan baris progress
`todo=N vuln=N safe=N`. Footer global selalu menampilkan
`i:seed o:scope a:profiles A:autorize 5:Compare`.

Tabel Endpoints: `#`, `Method`, `Path`, `Loc`, `Seeds`, `Notes` — dikelompokkan per status
tracking (`TODO → VULN → SAFE`) dengan header `── STATUS (N) ──`. Kolom
`Notes` menampilkan catatan manual tiap endpoint (edit via `n`); HTTP code baseline vs
attacker ditampilkan di screen Compare (`5`) agar tidak menduplikasi info. Di dalam tiap
section, urutan method tetap (`DELETE → PUT → PATCH → POST → GET → HEAD → lainnya`).

| Key | Aksi |
|-----|------|
| `1` `2` `3` `4` `5` `?` | Pindah screen Endpoints / Coverage / Events / Sitemap / Compare / Help |
| `q` / `ctrl+c` | Quit — report final (merge status) ditulis saat exit. Di Compare, `ctrl+c` menyalin teks yang diseleksi mouse dulu; tanpa seleksi tetap quit |
| `5` | Screen Compare: daftar findings autorize; kiri baseline (victim capture), kanan attacker (replay), bawah perbandingan body JSON |
| `j` `k` / `↑` `↓` | Di Compare: pindah finding; `/` atau `f` filter (method/template/profile/url/hasil compare/isi body) |
| `enter` | Di Compare: toggle centang `✓`/`☐` (sudah diuji ulang) pada finding terpilih; langsung tersimpan ke `findings.status.csv` |
| `c` | Di Compare: copy JSON finding terpilih |
| `r` | Refresh data |
| `i` | Modal tambah seed: nilai polos atau `label=nilai`; dedup; append ke ids-file; event lama `no-seed` langsung di-rematch |
| `d` | Modal tambah seed mode dedup-off (`d=nilai`): request yang match seed ini tidak di-dedup jika body JSON-nya berbeda; event lama `no-seed` langsung di-rematch |
| `o` | Overlay scope aktif dua section **ALLOW** / **DENY** (`Tab`/`→` ke DENY, `←` ke ALLOW): `a` tambah, `e` edit scope terpilih, `d` hapus, `↑/↓` pilih, `esc` tutup; file disimpan ke `BASE.scope.txt` (deny diawali `!`). Ingest hanya jalan jika minimal satu ALLOW ada; deny mengecualikan setelah allow |
| `a` | Modal attacker profiles (kredensial autorize): `n` baru, `e` edit, `d` hapus, `enter` detail, `esc` tutup (di Endpoints gunakan huruf kecil `a`) |
| `Shift+A` | Di Endpoints: jalankan `autorize` background untuk semua worklist target; notifikasi `Autorize started` lalu `Findings ready: <folder target>/findings.html` (log `findings.log`). Di screen lain `Shift+A`/`A` tetap membuka modal profiles |
| `↑` `↓` | Navigasi baris / pilih scope |
| `Shift+↑` `Shift+↓` | Di Endpoints: extend multi-select dari anchor; `Shift+Home`/`Shift+End` pilih sampai ujung; `Ctrl+A` pilih semua baris terlihat; `Esc` bersihkan seleksi. Footer menampilkan `Selected: N` |
| `enter` | Di Endpoints: tampilkan/sembunyikan detail panel; di Events: tampilkan/sembunyikan panel alasan + Request/Response; di Coverage/Sitemap: expand/collapse |
| `←` `→` | Di Events (panel detail terbuka): fokus pane Request / Response; `↑`/`↓`/PageUp/PageDown` scroll pane |
| `/` | Filter teks (Endpoints / Events) |
| `esc` | Tutup filter input, atau bersihkan filter prefix di Endpoints |
| `t` / `m` | Cycle filter hint (`all/MT/BULK`) / method |
| `x` | Buka picker status (`TODO/VULN/SAFE`): `↑`/`↓` pilih, `enter` simpan; jika ada multi-select, status diterapkan ke semua baris terpilih sekaligus; baris langsung regroup ke section status barunya (tulis sidecar segera) |
| `n` | Edit notes baris terpilih (modal input) |
| `u` | Toggle filter "hanya TODO" |
| `c` / `C` | Copy `example_url` / `example_body` (Events: copy event; Coverage: copy semua endpoint seed) |
| `f` | Toggle auto-follow di screen Events (klik/panah mem-pause follow otomatis) |
| `ctrl+d` | Clear history TUI dengan konfirmasi (tersedia di Endpoints dan Events); CSV/sidecar/report tidak dihapus |
| `g` | Di Sitemap: buka Endpoints terfilter prefix path node terpilih (tampil di header; `esc` clear) |

Detail panel menampilkan `keys:` (nama param query untuk query, `body_keys` untuk body,
`(path)` untuk path, gabungan untuk mixed), tracking `status` + `notes`, dan `hint:` untuk
`mismatch-test` / `bulk` hanya saat berlaku. Tag `BOLA-candidate` tidak ditampilkan; HTTP
code baseline vs attacker ada di screen Compare (`5`).

**Screen Events:** feed live satu baris per event (termasuk yang di-drop). `enter` membuka panel
di bawah tabel: alasan di atas (`out-of-scope` sebut scope aktif, `small-response` sebut `resp_len`
byte, `no-seed` sebut nilai event + seed terkonfigurasi), lalu pane **Request** (kiri) dan
**Response** (kanan) berisi request/response mentah dari live mirror (tidak dimodifikasi, tidak
dipotong; scroll per pane dengan `←`/`→` fokus lalu `↑`/`↓`/PageUp/PageDown`). Klik/panah
mem-pause follow; `f` lanjut.

**Screen Sitemap:** pohon `host → segmen path → template utuh → method` yang dibentuk hanya
dari kandidat worklist. Tiap node menampilkan rollup `endpoints` + `todo/tested/vuln/safe/skip`;
node dengan `vuln>0` berwarna merah. Urutan anak alfabetis; root host dan level pertama terbuka
saat pertama; refresh live mempertahankan state expand/cursor. Tekan `g` untuk lompat ke
Endpoints dengan filter prefix path node tersebut.

**Workflow status:** uji manual di Burp Repeater → tekan `x` → pilih status dengan `↑`/`↓` →
`enter` untuk menyimpan dan regroup ke section status tersebut → tambah catatan via `n` → `u`
untuk melihat sisa `TODO`. Untuk banyak endpoint sekaligus: `Shift+↑/↓` (atau `Ctrl+A`) memilih
beberapa baris, lalu `x` menerapkan satu status ke semua baris terpilih. Status disimpan di
`BASE.status.csv` dan menempel pada signature endpoint lintas sesi. Gunakan `--out` yang sama
per target agar status terbawa.

**Clear history TUI:** `ctrl+d` tersedia di screen Endpoints dan Events dan membuka
konfirmasi sebelum menghapus history tampilan TUI. Di Endpoints, group lama disembunyikan
dari tabel sampai endpoint tersebut mendapat hit baru; event/group baru muncul lagi dengan
status/notes yang dimuat dari sidecar. File `BASE.events.csv`, `BASE.status.csv`, dan report
tidak dihapus, dan report saat exit tetap memuat seluruh worklist.

**Seed & scope saat runtime:**
- `i` menambah seed ke memori dan append ke ids-file (`--ids-file`, default `ids.txt`
  di folder `--out`).
  Seed baru berlaku mulai traffic berikutnya; traffic lama tidak di-scan ulang.
- `o` mengelola scope aktif dalam dua section **ALLOW** dan **DENY** (`Tab`/`←`/`→` pindah
  section; `a`/`e`/`d` bekerja pada section fokus). Scope ALLOW yang ditambah atau diedit ditulis
  ke `BASE.scope.txt`; scope DENY ditulis dengan prefix `!`. Scope dari `--scope` yang diedit
  menjadi entri file. Menghapus scope tidak menghapus baris worklist/events lama. Deny tanpa
  ALLOW tidak mengaktifkan ingest (default deny tetap wajib minimal satu ALLOW).
- Saat startup live, scope aktif = union(`--scope` + isi `BASE.scope.txt`). Jika keduanya
  kosong, tool menolak jalan.
- Penulisan runtime hanya untuk data user: `BASE.status.csv` (status/notes), ids-file (`i`),
  `BASE.scope.txt` (`o`), `profiles.yaml` target (`a`), dan `findings.status.csv`
  (centang Compare via `enter`). Report CSV/XLSX/sitemap ditulis saat shutdown atau `export`.

**Screen Compare (key `5`):** membaca `<folder target>/findings.json` hasil autorize dan
menampilkan split view **baseline (victim capture) | attacker (replay)** per finding:
HTTP code, header/body request, response body (JSON di-highlight), header yang diganti, dan
panel **Body comparison** (format JSON, status `same` / `json-diff` / `text-diff` /
`attacker-empty` / `baseline-empty` / `unavailable` / `ERROR`). Diff entry diberi warna:
added=hijau, removed=merah, changed=kuning. Tabel punya kolom **Check** (`✓` = sudah diuji
ulang, `☐` = belum); tekan `enter` untuk toggle, nilainya langsung ditulis ke
`findings.status.csv` dan otomatis di-load kembali saat sesi dibuka lagi. `j`/`k` atau
`↑`/`↓` pindah finding, `/` atau `f` filter, `c` copy JSON finding. Untuk menyalin teks
tertentu, drag mouse di panel baseline/attacker/diff lalu tekan `ctrl+c`. Tidak ada verdict
otomatis; user memutuskan VULN/SAFE.

**Attacker profiles (autorize):** tekan `a` (di Endpoints; `A` di screen lain) untuk menyimpan kredensial
attacker ke `<folder target>/profiles.yaml` (default: `profiles.yaml` di folder `--out`;
override `--profiles-file PATH`). Daftar profil punya kolom `#`, `Profile`, `Headers`;
`n` profil baru, `e` edit, `d` hapus (konfirmasi), `enter` toggle detail header, `esc`
tutup. Di editor: isi `Profile name` lalu baris `Key` / `Value` — `Key` adalah nama header
persis seperti di Burp (`Cookie`, `Authorization`, `X-CSRF-Token`, `X-User-ID`, dll), `Value`
adalah nilai mentah hasil copy dari Burp (tanpa parsing). `Tab` pindah field, `ctrl+t` atau
tombol `+ Tambah baris` menambah baris, tombol `Hapus` menghapus baris, `ctrl+s` atau
`Enter` di field menyimpan, `esc` batal. Key duplikat ditimpa (nilai terakhir menang);
penulisan YAML atomik dan langsung persist.

```yaml
profiles:
  - name: attacker_user_b
    headers:
      Cookie: session=xxx; csrf=yyy
      X-CSRF-Token: zzz
  - name: attacker_admin
    headers:
      Authorization: Bearer zzz
```

Jika `textual` belum terinstall, tool tetap jalan dalam mode CLI biasa dan
mencetak pesan `pip install textual`. Jika `pyyaml` belum terinstall, modal profiles
menampilkan pesan `pip install pyyaml` tanpa menghentikan TUI.

---

## autorize (Active Verification Terpisah)

`autorize/` adalah tool CLI aktif terpisah dari `idwatch`. `idwatch` tetap pasif; `autorize`
membaca worklist + arsip raw request dari `idwatch`, mengganti kredensial attacker per request
sesuai `profiles.yaml`, lalu mengirim replay aktif ke target. Semua keputusan VULN/SAFE manual:
output mencatat HTTP code baseline vs attacker, request/response body baseline (dari capture
`idwatch`) dan attacker (dari replay), plus perbandingan body JSON, tanpa verdict otomatis.

### Alur via TUI
1. Selesaikan capture di `idwatch` sampai worklist tersedia (`BASE.csv`).
2. Tekan `a` untuk membuka modal Attacker Profiles dan isi `profiles.yaml` target.
   `Key` = nama header persis Burp (`Cookie`, `Authorization`, `X-CSRF-Token`, ...), `Value` =
   nilai mentah. Key duplikat ditimpa. Tiap profil punya field `enabled` (default `true`
   bila field tidak ada); profil `enabled: false` tetap tersimpan tapi di-skip oleh
   autorize/replay. Checkbox Enabled di editor dan kolom Status di daftar profil mengatur
   serta menampilkan state ini.
3. Di screen Endpoints tekan `Shift+A`. TUI menjalankan background:
   `python -m autorize.autorize --worklist <BASE.csv> --profiles <profiles.yaml> --out <folder target>/findings`.
4. Notifikasi menampilkan `Autorize started (log: ...)` lalu
   `Findings ready: <folder target>/findings.html`.

### Alur CLI
```bash
python3 autorize/autorize.py \
  --worklist out/vercel/report.csv \
  --profiles out/vercel/profiles.yaml \
  --out out/vercel/findings \
  --profile attacker_user_b \
  --rate 5 \
  --timeout 15 \
  --retries 1
```
Atau via module: `python3 -m autorize.autorize --worklist ...`.

| Flag | Deskripsi |
|------|-----------|
| `--worklist PATH` | Wajib. Worklist `BASE.csv` hasil idwatch |
| `--profiles PATH` | `profiles.yaml` attacker (default: `profiles.yaml` di folder worklist) |
| `--bodies-dir PATH` | Folder arsip raw request + response (default: `BASE.bodies` di sebelah worklist) |
| `--events PATH` | `BASE.events.csv` untuk baseline `resp_body` (default: di sebelah worklist) |
| `--max-resp-body BYTES` | Batas response body attacker yang disimpan per replay (default: 65536; `0` = kosongkan) |
| `--out BASE` | Base output `findings` (default: `findings` di folder worklist); menulis `BASE.html`, `BASE.csv`, `BASE.json` |
| `--profile NAME` | Filter satu nama profile (default: semua profile) |
| `--rate N` | Batas request/detik (default: 5; `<= 0` tanpa batas) |
| `--timeout DETIK` | Timeout per request (default: 15) |
| `--retries N` | Retry untuk error koneksi/timeout (default: 1) |
| `--workers N` | Jumlah worker paralel (default: 4) |

### Aturan kredensial kondisional per request
- Hanya header yang ada di **baseline request** DAN ada di **profile** yang nilainya diganti.
- Header profile yang tidak ada di baseline **tidak pernah diinjeksi** (mis. profile punya
  `Cookie` + `X-CSRF-Token`, request baseline hanya punya `Cookie` → hanya `Cookie` diganti;
  `X-CSRF-Token` tidak ditambahkan).
- Header baseline yang tidak ada di profile dibiarkan nilai victim.
- Endpoint tanpa irisan header baseline ↔ profile di-skip (tidak dikirim).
- Profil dijalankan untuk semua endpoint worklist yang punya raw request cocok (method + URL/
  template); raw request dibaca dari `BASE.bodies/<scope>.txt` hasil `raw_request` IdMirror.

### Output dan arti
- `findings.html`: tabel berisi method, template, seed, profile, baseline/attacker HTTP code,
  kolom collapsible **Request (baseline | attacker)** dan **Response (baseline | attacker)**
  (body JSON di-highlight), serta **Body comparison** (diff JSON berwarna). **Bukan verdict**.
- `findings.csv`: `method, template, seed, profile, baseline_http_status, attacker_http_status,
  replaced_headers, replaced_header_names, baseline_request_headers, attacker_request_headers,
  baseline_request_body, attacker_request_body, baseline_resp_body, attacker_resp_body,
  baseline_resp_content_type, attacker_resp_content_type, attacker_resp_truncated,
  body_equal, body_format, baseline_empty, attacker_empty, body_diff, error, url`.
- `findings.json`: `{meta, findings}`; tiap finding juga punya `body_comparison` JSON:
  `{equal, format, baseline_empty, attacker_empty, baseline_len, attacker_len, diff,
  diff_truncated, attacker_available}`. `diff` berisi entry `{path, kind, baseline, attacker}`.
- `baseline_http_status` = HTTP code response victim yang tercatat di worklist idwatch.
  `attacker_http_status` = HTTP code hasil replay aktif profile attacker. Error koneksi/timeout
  mengisi `error` dan `attacker_http_status` kosong (retry sesuai `--retries`).
- `baseline_resp_body` diambil dari `BASE.events.csv` (fallback ke archive response),
  `attacker_resp_body` dari replay aktif dibatasi `--max-resp-body`. Body kosong/di luar batas
  dicatat faktual (`attacker_empty` / `attacker_resp_truncated`) tanpa verdict.
- Redirect tidak diikuti secara otomatis; code redirect dicatat apa adanya.

### Edge case
- Raw request tidak ada / worklist tanpa pasangan archive → warning + endpoint di-skip.
- Semua endpoint di-skip karena header mismatch → exit 0 dengan findings kosong + warning.
- Koneksi gagal/timeout setelah retry → baris finding berisi `error`, tanpa verdict.
- `pyyaml` dibutuhkan untuk `profiles.yaml`; replay HTTP memakai stdlib (`http.client`),
  tidak butuh `httpx`/`requests`.

---

## Format Seed

Cara tercepat: flag `--id` (tanpa file).

```bash
--id 1042
--id user_id=1042
--id 550e8400-e29b-41d4-a716-446655440000
```

Alternatif lewat file `ids.txt` (satu ID per baris, komentar `#`, hot-reload):

```
# ids.txt
1042              # numerik
ABC123            # alfanumerik
user_id=1042      # label -> placeholder {user_id}
d=1042            # dedup-off: beda body JSON = baris worklist terpisah
550e8400-e29b...  # UUID
```

Label via `--id label=VALUE` atau baris `label=VALUE` di ids-file → placeholder `{label}` di
template. Tanpa label → placeholder `{seeder}`.

Toggle dedup-off (`d=VALUE`, `d:VALUE`, atau key `d` di TUI) membuat seed tersebut tidak
di-dedup antar body JSON berbeda: payload yang sama tetap satu baris, payload beda menjadi
baris terpisah (mis. operasi GraphQL berbeda di endpoint yang sama). Seed ditandai tag
`dedup-off`; bodi dibandingkan setelah normalisasi JSON (urutan key/whitespace diabaikan).

---

## File Output

| File | Deskripsi |
|------|-----------|
| `BASE.events.csv` | Live append mentah, satu baris per event yang match (tanpa dedup); kolom `http_status`, `resp_content_type`, dan `resp_body` (response body ter-capture, dipotong ke `--max-resp-body`) |
| `BASE.csv` | Worklist grouped: satu baris per kandidat unik (dedup), termasuk `query_keys`, `http_status`, `status`, `notes`, `first_seen`, `last_seen` |
| `BASE.xlsx` | Tiga sheet: `endpoints`, `coverage` (seed → endpoint unik), `sitemap` |
| `BASE.sitemap.csv` | Pohon kandidat dari worklist: kolom `node, depth, methods, endpoints, todo, tested, vuln, safe, skip`; `methods` hanya terisi di baris daun template |
| `BASE.status.csv` | Sidecar status tracking user: `group_key, status, notes, updated_at`; ditulis segera saat berubah dan di-merge ke report |
| `BASE.scope.txt` | Daftar scope persisten (satu per baris) dari edit TUI; baris tanpa prefix = ALLOW, baris `!` = DENY (opsional header `# deny`); `--scope` CLI tidak ditulis ke file ini |
| `profiles.yaml` | Kredensial attacker per target dari modal TUI `a` (format `profiles: [{name, headers}]`); dibaca autorize |
| `findings.html` / `.csv` / `.json` / `.log` | Output `autorize` per target dari `Shift+A` di Endpoints: HTTP code baseline vs attacker + request/response body baseline vs attacker + `body_comparison` JSON; tanpa verdict otomatis |
| `findings.status.csv` | Sidecar centang Compare: `group_key, checked, updated_at`; ditulis segera saat toggle `enter` dan otomatis di-load saat Compare dibuka |
| `BASE.bodies/<scope>.txt` | Arsip full raw HTTP request (request line + headers + body) plus section `--- RESPONSE ---` berisi `Content-Type` dan response body untuk event yang lolos semua filter (scope, seed, `resp_len >= 700`, source/path); satu entry dipisah `---`; nama file dari segmen terakhir path scope (mis. `https://vercel.com/api/v1` → `v1.txt`, `vercel.com` → `vercel_com.txt`) |

Worklist dedup: varian trailing/duplicate slash, urutan param query, case method, dan seed
berbeda pada endpoint sama digabung menjadi satu baris (`sample_ids` berisi semua seed).
Pengecualian: seed dengan toggle dedup-off tidak digabung bila body JSON-nya berbeda.
`BASE.events.csv` tetap log mentah tanpa dedup.

---

## Tag

| Tag | Arti |
|-----|------|
| `BOLA-candidate` | Seed match di path/query/body (tetap di CSV/XLSX; tidak ditampilkan di TUI) |
| `mismatch-test` | Seed **sama** muncul di path **DAN** body (test mismatch manual); di TUI hanya hint detail |
| `bulk` | Seed di dalam JSON array; di TUI hanya hint detail |
| `dedup-off` | Seed match dengan toggle dedup-off; beda body JSON menjadi baris worklist terpisah |

---

## Urutan Prioritas (hanya untuk sorting report)

`DELETE/PUT/PATCH` > `POST` > `GET/HEAD` > lainnya

---

## Aturan Scope

- **Domain** (`vercel.com`): host exact ATAU subdomain (`*.vercel.com`), semua path/scheme
- **URL Prefix** (`https://vercel.com/api`): scheme+host exact, path prefix `/api` (boundary per segmen)
- **Default deny**: minimal satu scope ALLOW aktif dari `--scope` atau `BASE.scope.txt`; daftar DENY saja tidak cukup
- Scope aktif saat startup = union(`--scope` + isi `BASE.scope.txt`)
- **Deny (out-of-scope)** ditulis dengan prefix `!` di `BASE.scope.txt` (atau dikelola via TUI `o` section DENY). Semantik: `any(allow) and not any(deny)` — deny mengecualikan URL yang sudah lolos allow.

Contoh:
```bash
--scope vercel.com                    # domain + subdomain
--scope https://vercel.com/api        # hanya https, host exact, path /api*
--scope vercel.com --scope https://api.other.com/v1  # union (OR)

# BASE.scope.txt
# allow
vercel.com
https://api.example.com/v1
# deny
!staging.vercel.com                   # kecualikan subdomain staging
!https://api.example.com/v1/internal  # kecualikan prefix internal
```

---

## Build Burp Extension

`burp/IdMirror.jar` sudah tersedia di repo (langsung load di Burp Extender; sudah termasuk
capture `resp_content_type` + `resp_body`). Untuk compile ulang dari source `burp/IdMirror.java`,
Anda perlu `montoya-api.jar` dari instalasi Burp Suite (tidak disertakan di repo):

```bash
cd burp
javac --release 17 -cp /path/ke/montoya-api.jar IdMirror.java
jar cf IdMirror.jar IdMirror*.class META-INF/services/burp.api.montoya.BurpExtension
# Load IdMirror.jar di Burp Extender (tab Extensions → Installed → Add)
```

**Non-blocking**: worker thread + timeout 2 detik + discard policy. Browsing **tidak pernah stall**.
Batas response body default 64KB; override via system property `-Didwatch.maxRespBody=BYTES`
saat menjalankan Burp. Response non-teks (di luar JSON/text/XML) tidak di-mirror (`resp_body=null`).

> **Penting:** `--release 17` menghasilkan class file versi 61 (Java 17), cocok dengan `montoya-api.jar`.
> Tanpa itu, JDK 21+ menghasilkan versi 65 yang bisa ditolak Burp dengan error
> `Extension class is not a recognized type`. File `META-INF/services/burp.api.montoya.BurpExtension`
> (isi: `IdMirror`) juga disertakan di JAR.

---

## Keamanan & Batasan

- **idwatch core passive** — zero outbound request ke target; tidak handle auth/exploit
- **autorize terpisah dan aktif** — hanya mengirim replay saat user menjalankan CLI atau
  `Shift+A`; output HTTP code + perbandingan body faktual tanpa verdict otomatis
- **BOLA only** — tidak ada BFLA, heuristik role/admin
- **Localhost only** — ingest bind `127.0.0.1` saja
- **Drop-before-store** — out-of-scope / tidak ada seed **tidak pernah** ditulis ke disk

---

## Troubleshooting

| Masalah | Solusi |
|---------|---------|
| `openpyxl not installed` | XLSX dilewati, CSV + sitemap CSV tetap jalan. `pip install openpyxl` untuk XLSX |
| `TUI requires 'textual'` | `pip install textual`. Tanpa itu tool fallback ke mode CLI biasa |
| `pyyaml tidak terinstal` saat buka modal profiles (`a`) | `pip install pyyaml` untuk menyimpan/membaca `profiles.yaml` |
| `worklist belum ada` saat `Shift+A` | Worklist `BASE.csv` belum ditulis; jalankan `python3 idwatch.py export --out BASE` atau selesaikan sesi lalu buka viewer TUI |
| `Findings ready` tidak muncul | Cek `findings.log` di folder target; pastikan `--profiles` berisi header yang sama dengan baseline request |
| `autorize` skip semua endpoint | Baseline request tidak punya header yang cocok dengan profile (header profile tidak pernah diinjeksi) atau raw request archive `BASE.bodies` kosong |
| `IdMirror.jar` tidak load | Pastikan Burp 2023.x+ (Montoya API); compile ulang dengan `--release 17` dan `montoya-api.jar` Burp Anda (pastikan `burp/META-INF/services/burp.api.montoya.BurpExtension` ikut masuk JAR) |
| Tidak ada event | Cek scope aktif (`--scope` atau `BASE.scope.txt`) match target, seed ada di `--id`/`ids.txt`, Burp Proxy intercept ON |
| Port 9000 bentrok | `IdMirror.java` hardcode `9000`; ubah `INGEST_URL` lalu recompile, atau bebaskan port 9000 |
| Default deny saat startup | Isi minimal satu `--scope` atau `BASE.scope.txt`; kosongkan tidak diizinkan |

---

## Disclaimer

**Hanya untuk testing yang diotorisasi.** User bertanggung jawab penuh atas compliance scope.
