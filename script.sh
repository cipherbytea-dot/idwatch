#!/usr/bin/env bash
# Wrapper sesi idwatch: simpan konfigurasi per target dan lanjutkan sesi sebelumnya.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

REG_DIR="out/.sessions"
LAST_FILE="out/.last_session"

die() {
  printf '[script] error: %s\n' "$*" >&2
  exit 1
}

info() {
  printf '[script] %s\n' "$*"
}

usage() {
  cat <<'EOF'
idwatch session wrapper — otomatiskan sesi live dan resume per target.

Pemakaian:
  ./script.sh                                  Lanjutkan sesi terakhir (default)
  ./script.sh resume [NAMA] [opsi]             Lanjutkan sesi target tertentu
  ./script.sh start [opsi]                     Mulai / perbarui sesi target
  ./script.sh list                             Tampilkan semua sesi target
  ./script.sh --help                           Tampilkan bantuan ini

Opsi umum:
  --name NAMA          Nama sesi/target (folder default: out/NAMA)
  --out BASE           Path base laporan manual (default: out/NAMA/report)
  --no-tui             Jalankan idwatch.py mode CLI biasa (tanpa Textual)
  --gui                Jalankan idwatch.py mode web GUI (FastAPI di 127.0.0.1)
  --gui-port PORT      Port web GUI (default: 9001)
  -h, --help           Tampilkan bantuan ini

Opsi start (diteruskan ke idwatch.py dan disimpan):
  --scope VALUE        Scope target (wajib untuk sesi baru; boleh diulang)
  --ids-file PATH      File seed (default: <folder target>/ids.txt)
  --profiles-file PATH File kredensial attacker (default: <folder target>/profiles.yaml)
  --id [label=]VALUE   Seed tambahan (boleh diulang)
  --include REGEX      Filter path yang dipertahankan
  --exclude REGEX      Filter path yang dibuang
  --port PORT          Port ingest (default: 9000, hanya mode TUI/CLI)
  --max-body BYTES     Batas ukuran body JSON (default: 65536)
  --max-resp-body BYTES Batas ukuran response body yang disimpan (default: 65536)
  --proxy-only         Hanya event dari Burp Proxy
  --learn              Reserved, default OFF

Contoh:
  ./script.sh start --scope https://target.com/api
  ./script.sh start --name alpha --scope https://api.alpha.com --ids-file ids.txt
  ./script.sh start --gui --scope https://target.com/api
  ./script.sh
  ./script.sh resume alpha
  ./script.sh --gui
  ./script.sh --no-tui
  ./script.sh list

Catatan:
  - Scope dari "start --scope ..." disimpan ke BASE.scope.txt milik target itu.
  - ids.txt dan profiles.yaml disimpan di folder target (bukan root proyek).
  - Seed di ids-file dan status/events/worklist otomatis dipakai ulang saat resume.
  - Target beda memakai folder sesi berbeda; tidak saling menimpa.
EOF
}

ensure_profiles_file() {
  local path="$1"
  [ -e "$path" ] && return 0
  mkdir -p -- "$(dirname -- "$path")"
  cat > "$path" <<'YAML'
# Attacker credential profiles (autorize). Edit via idwatch TUI: key a
# (di screen Endpoints; key A di screen lain).
# Satu profil = headers dict; key = nama header Burp, value = nilai mentah.
profiles: []
YAML
}

ensure_ids_file() {
  local path="$1" allow_legacy="$2"
  [ -e "$path" ] && return 0
  mkdir -p -- "$(dirname -- "$path")"
  if [ "$allow_legacy" -eq 1 ] && [ -f "ids.txt" ]; then
    cp -- "ids.txt" "$path"
    info "migrasi seed: ids.txt -> $path"
  else
    : > "$path"
  fi
}

trim_value() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

validate_scope() {
  python3 - "$1" <<'PY'
import sys
from idwatch_core.matcher import parse_scope

try:
    parse_scope(sys.argv[1])
except Exception as exc:
    print(f"scope tidak valid: {exc}", file=sys.stderr)
    raise SystemExit(1)
PY
}

scope_host() {
  python3 - "$1" <<'PY'
import sys
from idwatch_core.matcher import parse_scope

print(parse_scope(sys.argv[1]).host)
PY
}

slugify() {
  printf '%s' "$1" \
    | tr '[:upper:]' '[:lower:]' \
    | sed -E 's/[^a-z0-9._-]+/_/g; s/^[._-]+//; s/[._-]+$//'
}

validate_session_name() {
  if ! [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
    die "nama sesi tidak valid: '$1' (gunakan huruf, angka, titik, garis bawah, strip; diawali huruf/angka)"
  fi
}

read_scope_lines() {
  local path="$1"
  [ -f "$path" ] || return 0
  python3 - "$path" <<'PY'
import sys

with open(sys.argv[1], encoding="utf-8", errors="replace") as fh:
    for line in fh:
        s = line.strip()
        if s and not s.startswith("#"):
            print(s)
PY
}

write_session_state() {
  local base="$1"
  shift
  local state="${base}.session.args"
  local tmp="${state}.tmp.$$"
  mkdir -p -- "$(dirname -- "$base")"
  printf '%s\0' "$@" > "$tmp"
  mv -f -- "$tmp" "$state"
}

run_idwatch() {
  local no_tui="$1"
  local gui_mode="$2"
  shift 2
  local -a replay_args=("$@")
  local -a cmd=(python3 idwatch.py)
  if [ "$gui_mode" -eq 1 ]; then
    cmd+=("${replay_args[@]}")
  else
    cmd+=("${replay_args[@]}")
    if [ "$no_tui" -eq 0 ]; then
      cmd+=(--tui)
    fi
  fi
  info "menjalankan: ${cmd[*]}"
  exec "${cmd[@]}"
}

cmd_start() {
  local name="" base="" no_tui=0 gui_mode=0 gui_port=9001 ids_file="" profiles_file=""
  local -a raw_scopes=() scopes=() extra_args=()

  while [ $# -gt 0 ]; do
    case "$1" in
      -h|--help)
        usage
        exit 0
        ;;
      --name)
        [ $# -ge 2 ] || die "opsi --name butuh nilai"
        name="$2"
        [ -n "$name" ] || die "--name tidak boleh kosong"
        shift 2
        ;;
      --name=*)
        name="${1#*=}"
        [ -n "$name" ] || die "--name tidak boleh kosong"
        shift
        ;;
      --out)
        [ $# -ge 2 ] || die "opsi --out butuh nilai"
        base="$2"
        [ -n "$base" ] || die "--out tidak boleh kosong"
        shift 2
        ;;
      --out=*)
        base="${1#*=}"
        [ -n "$base" ] || die "--out tidak boleh kosong"
        shift
        ;;
      --no-tui)
        no_tui=1
        shift
        ;;
      --tui)
        no_tui=0
        shift
        ;;
      --gui)
        gui_mode=1
        no_tui=1
        shift
        ;;
      --gui-port)
        [ $# -ge 2 ] || die "opsi --gui-port butuh nilai"
        gui_port="$2"
        shift 2
        ;;
      --gui-port=*)
        gui_port="${1#*=}"
        shift
        ;;
      --scope)
        [ $# -ge 2 ] || die "opsi --scope butuh nilai"
        raw_scopes+=("$2")
        shift 2
        ;;
      --scope=*)
        raw_scopes+=("${1#*=}")
        shift
        ;;
      --ids-file)
        [ $# -ge 2 ] || die "opsi --ids-file butuh nilai"
        ids_file="$2"
        [ -n "$ids_file" ] || die "--ids-file tidak boleh kosong"
        shift 2
        ;;
      --ids-file=*)
        ids_file="${1#*=}"
        [ -n "$ids_file" ] || die "--ids-file tidak boleh kosong"
        shift
        ;;
      --profiles-file)
        [ $# -ge 2 ] || die "opsi --profiles-file butuh nilai"
        profiles_file="$2"
        [ -n "$profiles_file" ] || die "--profiles-file tidak boleh kosong"
        shift 2
        ;;
      --profiles-file=*)
        profiles_file="${1#*=}"
        [ -n "$profiles_file" ] || die "--profiles-file tidak boleh kosong"
        shift
        ;;
      --id)
        [ $# -ge 2 ] || die "opsi --id butuh nilai"
        extra_args+=(--id "$2")
        shift 2
        ;;
      --id=*)
        extra_args+=(--id "${1#*=}")
        shift
        ;;
      --include)
        [ $# -ge 2 ] || die "opsi --include butuh nilai"
        extra_args+=(--include "$2")
        shift 2
        ;;
      --include=*)
        extra_args+=(--include "${1#*=}")
        shift
        ;;
      --exclude)
        [ $# -ge 2 ] || die "opsi --exclude butuh nilai"
        extra_args+=(--exclude "$2")
        shift 2
        ;;
      --exclude=*)
        extra_args+=(--exclude "${1#*=}")
        shift
        ;;
      --port)
        [ $# -ge 2 ] || die "opsi --port butuh nilai"
        extra_args+=(--port "$2")
        shift 2
        ;;
      --port=*)
        extra_args+=(--port "${1#*=}")
        shift
        ;;
      --max-body)
        [ $# -ge 2 ] || die "opsi --max-body butuh nilai"
        extra_args+=(--max-body "$2")
        shift 2
        ;;
      --max-body=*)
        extra_args+=(--max-body "${1#*=}")
        shift
        ;;
      --max-resp-body)
        [ $# -ge 2 ] || die "opsi --max-resp-body butuh nilai"
        extra_args+=(--max-resp-body "$2")
        shift 2
        ;;
      --max-resp-body=*)
        extra_args+=(--max-resp-body "${1#*=}")
        shift
        ;;
      --proxy-only)
        extra_args+=(--proxy-only)
        shift
        ;;
      --learn)
        extra_args+=(--learn)
        shift
        ;;
      *)
        die "opsi tidak dikenal untuk start: $1 (lihat ./script.sh --help)"
        ;;
    esac
  done

  local s t dup u
  for s in "${raw_scopes[@]+"${raw_scopes[@]}"}"; do
    t="$(trim_value "$s")"
    [ -n "$t" ] || die "scope tidak boleh kosong"
    validate_scope "$t" || die "scope tidak valid: $t"
    dup=0
    for u in "${scopes[@]+"${scopes[@]}"}"; do
      if [ "$u" = "$t" ]; then
        dup=1
        break
      fi
    done
    if [ "$dup" -eq 0 ]; then
      scopes+=("$t")
    fi
  done

  if [ -z "$name" ]; then
    if [ ${#scopes[@]} -gt 0 ]; then
      local host slug
      host="$(scope_host "${scopes[0]}")"
      slug="$(slugify "$host")"
      [ -n "$slug" ] || slug="target"
      name="$slug"
    else
      die "butuh --name atau --scope untuk menentukan sesi target"
    fi
  fi
  validate_session_name "$name"

  if [ -z "$base" ]; then
    base="out/${name}/report"
  fi
  while [ "${base%/}" != "$base" ] && [ "$base" != "/" ]; do
    base="${base%/}"
  done
  [ -n "$base" ] || die "--out tidak boleh kosong"
  [ "$base" != "/" ] || die "--out tidak boleh root filesystem"

  local reg_file="${REG_DIR}/${name}"
  if [ -f "$reg_file" ]; then
    local reg_base
    reg_base="$(head -n 1 -- "$reg_file")"
    if [ "$reg_base" != "$base" ]; then
      die "nama sesi '$name' sudah dipakai untuk base '$reg_base'; gunakan --name lain atau hapus $reg_file"
    fi
  fi
  if [ -d "$REG_DIR" ]; then
    local other_reg other_name other_base
    for other_reg in "$REG_DIR"/*; do
      [ -f "$other_reg" ] || continue
      other_name="$(basename -- "$other_reg")"
      [ "$other_name" = "$name" ] && continue
      other_base="$(head -n 1 -- "$other_reg")"
      if [ "$other_base" = "$base" ]; then
        die "base '$base' sudah dipakai sesi '$other_name'; gunakan base/nama lain"
      fi
    done
  fi

  local scope_file="${base}.scope.txt"
  local existing_values=""
  if [ -f "$scope_file" ]; then
    existing_values="$(read_scope_lines "$scope_file")"
  fi

  if [ ${#scopes[@]} -eq 0 ]; then
    if [ -z "$existing_values" ]; then
      die "scope wajib untuk sesi baru: tambahkan --scope VALUE atau isi $scope_file"
    fi
  else
    if [ -n "$existing_values" ]; then
      local existing_sorted new_sorted
      existing_sorted="$(printf '%s\n' "$existing_values" | sort -u)"
      new_sorted="$(printf '%s\n' "${scopes[@]}" | sort -u)"
      if [ "$existing_sorted" != "$new_sorted" ]; then
        die "scope sesi '$name' berbeda dengan isi $scope_file; gunakan --name lain atau hapus file scope lama jika ingin reset"
      fi
    else
      mkdir -p -- "$(dirname -- "$scope_file")"
      local scope_tmp="${scope_file}.tmp.$$"
      printf '%s\n' "${scopes[@]}" > "$scope_tmp"
      mv -f -- "$scope_tmp" "$scope_file"
    fi
  fi

  local target_dir
  target_dir="$(dirname -- "$base")"
  [ -n "$target_dir" ] || target_dir="."
  if [ -z "$ids_file" ]; then
    ids_file="${target_dir}/ids.txt"
  fi
  if [ -z "$profiles_file" ]; then
    profiles_file="${target_dir}/profiles.yaml"
  fi
  ensure_ids_file "$ids_file" 0
  ensure_profiles_file "$profiles_file"

  local -a replay_args=(
    --out "$base" --ids-file "$ids_file" --profiles-file "$profiles_file"
  )
  if [ ${#extra_args[@]} -gt 0 ]; then
    replay_args+=("${extra_args[@]}")
  fi

  mkdir -p -- "$REG_DIR" "$(dirname -- "$LAST_FILE")"
  write_session_state "$base" "${replay_args[@]}"
  printf '%s\n' "$base" > "${reg_file}.tmp.$$"
  mv -f -- "${reg_file}.tmp.$$" "$reg_file"
  printf '%s\n' "$base" > "${LAST_FILE}.tmp.$$"
  mv -f -- "${LAST_FILE}.tmp.$$" "$LAST_FILE"

  info "sesi '$name' siap; scope: $scope_file; base: $base"
  if [ "$gui_mode" -eq 1 ]; then
    replay_args=(web --port "$gui_port" "${replay_args[@]}")
  fi
  run_idwatch "$no_tui" "$gui_mode" "${replay_args[@]}"
}

cmd_resume() {
  local name="" base="" no_tui=0 gui_mode=0 gui_port=9001

  while [ $# -gt 0 ]; do
    case "$1" in
      -h|--help)
        usage
        exit 0
        ;;
      --name)
        [ $# -ge 2 ] || die "opsi --name butuh nilai"
        name="$2"
        [ -n "$name" ] || die "--name tidak boleh kosong"
        shift 2
        ;;
      --name=*)
        name="${1#*=}"
        [ -n "$name" ] || die "--name tidak boleh kosong"
        shift
        ;;
      --out)
        [ $# -ge 2 ] || die "opsi --out butuh nilai"
        base="$2"
        [ -n "$base" ] || die "--out tidak boleh kosong"
        shift 2
        ;;
      --out=*)
        base="${1#*=}"
        [ -n "$base" ] || die "--out tidak boleh kosong"
        shift
        ;;
      --no-tui)
        no_tui=1
        shift
        ;;
      --tui)
        no_tui=0
        shift
        ;;
      --gui)
        gui_mode=1
        no_tui=1
        shift
        ;;
      --gui-port)
        [ $# -ge 2 ] || die "opsi --gui-port butuh nilai"
        gui_port="$2"
        shift 2
        ;;
      --gui-port=*)
        gui_port="${1#*=}"
        shift
        ;;
      -*)
        die "opsi tidak dikenal untuk resume: $1 (gunakan start untuk mengubah konfigurasi)"
        ;;
      *)
        if [ -n "$name" ]; then
          die "argumen berlebih: $1"
        fi
        name="$1"
        shift
        ;;
    esac
  done

  if [ -n "$name" ] && [ -n "$base" ]; then
    die "pilih salah satu: nama sesi atau --out BASE"
  fi

  if [ -n "$name" ]; then
    local reg_file="${REG_DIR}/${name}"
    if [ -f "$reg_file" ]; then
      base="$(head -n 1 -- "$reg_file")"
    elif [ -f "out/${name}/report.session.args" ]; then
      base="out/${name}/report"
    else
      die "sesi '$name' tidak ditemukan; jalankan ./script.sh list"
    fi
  elif [ -z "$base" ]; then
    if [ ! -f "$LAST_FILE" ]; then
      die "belum ada sesi tersimpan; mulai dengan ./script.sh start --scope ..."
    fi
    base="$(head -n 1 -- "$LAST_FILE")"
  fi

  local state_file="${base}.session.args"
  if [ ! -f "$state_file" ]; then
    die "state sesi tidak ditemukan: $state_file (mulai ulang dengan ./script.sh start ...)"
  fi

  local -a replay_args=()
  mapfile -d '' -t replay_args < "$state_file"
  if [ ${#replay_args[@]} -eq 0 ]; then
    die "state sesi kosong/rusak: $state_file"
  fi

  # Migrasi sesi lama: --ids-file ids.txt (root) -> <folder target>/ids.txt.
  local target_dir ids_path profiles_path ids_used profiles_used
  target_dir="$(dirname -- "$base")"
  [ -n "$target_dir" ] || target_dir="."
  ids_path="${target_dir}/ids.txt"
  profiles_path="${target_dir}/profiles.yaml"
  ids_used="$ids_path"
  profiles_used="$profiles_path"
  local have_profiles=0 i next
  for ((i = 0; i < ${#replay_args[@]}; i++)); do
    case "${replay_args[$i]}" in
      --ids-file)
        if [ $((i + 1)) -lt ${#replay_args[@]} ]; then
          next="${replay_args[$((i + 1))]}"
          if [ "$next" = "ids.txt" ]; then
            replay_args[$((i + 1))]="$ids_path"
            next="$ids_path"
          fi
          ids_used="$next"
        fi
        ;;
      --profiles-file)
        have_profiles=1
        if [ $((i + 1)) -lt ${#replay_args[@]} ]; then
          profiles_used="${replay_args[$((i + 1))]}"
        fi
        ;;
    esac
  done
  if [ "$have_profiles" -eq 0 ]; then
    replay_args+=(--profiles-file "$profiles_path")
  fi
  local legacy_ids=0
  [ "$ids_used" = "$ids_path" ] && legacy_ids=1
  ensure_ids_file "$ids_used" "$legacy_ids"
  ensure_profiles_file "$profiles_used"
  write_session_state "$base" "${replay_args[@]}"

  mkdir -p -- "$(dirname -- "$LAST_FILE")"
  printf '%s\n' "$base" > "${LAST_FILE}.tmp.$$"
  mv -f -- "${LAST_FILE}.tmp.$$" "$LAST_FILE"

  if [ -n "$name" ]; then
    info "melanjutkan sesi '$name' (base $base)"
  else
    info "melanjutkan sesi terakhir (base $base)"
  fi
  if [ "$gui_mode" -eq 1 ]; then
    replay_args=(web --port "$gui_port" "${replay_args[@]}")
  fi
  run_idwatch "$no_tui" "$gui_mode" "${replay_args[@]}"
}

cmd_list() {
  if [ $# -gt 0 ]; then
    case "$1" in
      -h|--help)
        usage
        exit 0
        ;;
      *)
        die "list tidak menerima argumen: $1"
        ;;
    esac
  fi

  local -a regs=()
  if [ -d "$REG_DIR" ]; then
    shopt -s nullglob
    regs=("$REG_DIR"/*)
    shopt -u nullglob
  fi

  if [ ${#regs[@]} -eq 0 ]; then
    printf 'Belum ada sesi tersimpan. Mulai: ./script.sh start --scope https://target.com/api\n'
    return 0
  fi

  local last_base=""
  if [ -f "$LAST_FILE" ]; then
    last_base="$(head -n 1 -- "$LAST_FILE")"
  fi

  local reg name base scopes events groups mark lines glines
  for reg in "${regs[@]}"; do
    [ -f "$reg" ] || continue
    name="$(basename -- "$reg")"
    base="$(head -n 1 -- "$reg")"
    scopes="$(read_scope_lines "${base}.scope.txt" | paste -sd ',' - | sed 's/,/, /g')"
    [ -n "$scopes" ] || scopes="(kosong)"

    events="0"
    if [ -f "${base}.events.csv" ]; then
      lines="$(wc -l < "${base}.events.csv")"
      events=$(( lines > 0 ? lines - 1 : 0 ))
    fi
    groups="-"
    if [ -f "${base}.csv" ]; then
      glines="$(wc -l < "${base}.csv")"
      groups=$(( glines > 0 ? glines - 1 : 0 ))
    fi

    mark=""
    if [ "$base" = "$last_base" ]; then
      mark=" (terakhir)"
    fi
    printf -- '- %s%s\n  scope  : %s\n  base   : %s\n  events : %s\n  groups : %s\n' \
      "$name" "$mark" "$scopes" "$base" "$events" "$groups"
  done
}

if [ $# -eq 0 ]; then
  cmd_resume
  exit 0
fi

case "$1" in
  start)
    shift
    cmd_start "$@"
    ;;
  resume)
    shift
    cmd_resume "$@"
    ;;
  list)
    shift
    cmd_list "$@"
    ;;
  -h|--help|help)
    usage
    ;;
  --name|--name=*|--out|--out=*|--no-tui|--tui|--gui)
    cmd_resume "$@"
    ;;
  *)
    die "perintah tidak dikenal: $1 (lihat ./script.sh --help)"
    ;;
esac
