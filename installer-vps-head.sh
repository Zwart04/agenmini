#!/usr/bin/env bash
# Pemasang mandiri untuk VPS Ubuntu/Debian kosong, tanpa Ollama.
set -Eeuo pipefail
DIR=/opt/agenmini
trap 'echo "Pemasangan berhenti pada baris $LINENO. Periksa pesan galat di atas, lalu jalankan pemasang lagi." >&2' ERR
fail() { echo "GAGAL: $*" >&2; exit 1; }
step() { printf '\n== %s ==\n' "$*"; }
ask() {
  local value=""
  if [[ "${AGEN_OTOMATIS:-0}" != 1 && -t 0 ]]; then
    read -r -p "$1 [$2]: " value || true
  fi
  printf '%s' "${value:-$2}"
}
[[ $(id -u) == 0 ]] || fail "Gunakan sudo bash $0 atau login sebagai root."
[[ -r /etc/os-release ]] || fail "Tidak bisa mengenali OS."
. /etc/os-release
case "$ID" in
  ubuntu|debian) ;;
  *) fail "Pemasang ini mendukung Ubuntu/Debian. Pilih Ubuntu 24.04 untuk VPS baru." ;;
esac
case "$(uname -m)" in
  x86_64|aarch64) ;;
  *) fail "Membutuhkan CPU amd64 atau arm64." ;;
esac
if [[ "${AGEN_PREFLIGHT_ONLY:-0}" == 1 ]]; then
  echo "Pemeriksaan OS/arsitektur berhasil: $ID $(uname -m)"
  exit 0
fi
step "1/5 Menyiapkan paket dan Docker"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y ca-certificates curl openssl tar coreutils iproute2 jq util-linux python3 gh git
if ! command -v docker >/dev/null; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL --retry 3 "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  cat > /etc/apt/sources.list.d/agenmini-docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/$ID
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
elif ! docker compose version >/dev/null 2>&1; then
  apt-get install -y docker-compose-plugin
fi
if command -v systemctl >/dev/null; then systemctl enable --now docker; fi
docker info >/dev/null || fail "Docker belum berjalan. Jalankan systemctl start docker."
docker compose version >/dev/null || fail "Docker Compose belum tersedia."
step "2/5 Menyalin aplikasi"
TMP=$(mktemp -d)
trap 'rm -rf -- "$TMP"' EXIT
sed -n '/^__ARSIP_DI_BAWAH__$/,$p' "$0" | tail -n +2 | base64 -d | tar -xz -C "$TMP"
mkdir -p "$DIR/data"
if [[ -f "$DIR/app/__init__.py" ]]; then
  BACKUP="$DIR/data/backup/install-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$BACKUP"; chmod 700 "$BACKUP"
  tar --exclude='./data' --exclude='./.git' --exclude='./dist' -czf "$BACKUP/code.tar.gz" -C "$DIR" .
  if [[ -f "$DIR/.env" ]]; then cp -p "$DIR/.env" "$BACKUP/env"; chmod 600 "$BACKUP/env"; fi
  # SQLite online backup includes WAL; never copy an open database file alone.
  if [[ -f "$DIR/data/db/agen.sqlite" ]]; then
    docker compose --project-directory "$DIR" -f "$DIR/docker-compose.standalone.yml" exec -T agen python -c 'from app import scheduler; scheduler.backup_db()'
  fi
  echo "Backup kode: $BACKUP/code.tar.gz"
fi
# Replace running shell scripts by rename: their open descriptors must keep
# reading the original inode until the current update command completes.
for script in agen-supervisor.sh agen-standalone agen; do
  NEXT=$(mktemp "$DIR/.$script.XXXXXX")
  install -m 755 "$TMP/$script" "$NEXT"
  mv -f "$NEXT" "$DIR/$script"
  rm -f "$TMP/$script"
done
cp -a "$TMP"/. "$DIR"/
# The old UI is code only; keep it in the private update backup, not the live app.
if [[ -d "$DIR/frontend" && -d "$DIR/app/static" && ! -L "$DIR/app/static" && -n "${BACKUP:-}" ]]; then
  mv "$DIR/app/static" "$BACKUP/legacy-static"
fi
if [[ -f "$DIR/frontend/DESIGN.md" && -f "$DIR/DESIGN.md" && ! -L "$DIR/DESIGN.md" && -n "${BACKUP:-}" ]]; then
  mv "$DIR/DESIGN.md" "$BACKUP/legacy-DESIGN.md"
fi
NEXT=$(mktemp /usr/local/bin/.agen.XXXXXX)
install -m 755 "$DIR/agen-standalone" "$NEXT"
mv -f "$NEXT" /usr/local/bin/agen
step "3/5 Pengaturan awal"
if [[ ! -f "$DIR/.env" ]]; then
  PORT=443
  if ss -ltnH | awk '{print $4}' | grep -qE '[:.]443$'; then PORT=8443; fi
  PORT=$(ask "Port web" "$PORT")
  [[ "$PORT" =~ ^[0-9]+$ && "$PORT" -ge 1 && "$PORT" -le 65535 ]] || fail "Port tidak valid."
  IP=$(curl -4fsS --max-time 8 https://api.ipify.org || true)
  IP=$(ask "IPv4 publik VPS" "${IP:-127.0.0.1}")
  [[ "$IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || fail "Masukkan IPv4 publik VPS."
  echo "Koneksi AI: local=model lokal tanpa Ollama, router=gateway OAuth, online=API kompatibel langsung"
  PROFILE="${AGEN_AI_PROFILE:-$(ask 'Pilih koneksi AI' 'online')}"
  case "$PROFILE" in
    1|local) PROFILE=local; BACKEND=local; INITIAL_MODEL=local ;;
    2|router) PROFILE=router; BACKEND=router; INITIAL_MODEL=pilih-model-di-9router ;;
    3|free|freellmapi|4|both) PROFILE=router; BACKEND=router; INITIAL_MODEL=pilih-model-di-9router ;;
    5|online) PROFILE=online; BACKEND=online; INITIAL_MODEL=online ;;
    *) fail "Pilihan tidak valid: local/router/free/both/online." ;;
  esac
  PW=$(openssl rand -hex 12)
  PASSWORD_MODE=$(ask 'Sandi web: otomatis atau sendiri' 'otomatis')
  if [[ "$PASSWORD_MODE" == sendiri ]]; then
    [[ -t 0 && "${AGEN_OTOMATIS:-0}" != 1 ]] || fail 'Sandi sendiri harus dimasukkan melalui terminal interaktif.'
    while true; do
      read -r -s -p 'Sandi baru (8–200 karakter, tanpa spasi/quote/$/#): ' PW;printf '\n'
      read -r -s -p 'Ulangi sandi: ' CONFIRM;printf '\n'
      if [[ "$PW" == "$CONFIRM" && "$PW" =~ ^[A-Za-z0-9_@%+=:,./!?-]{8,200}$ ]]; then break;fi
      echo 'Sandi tidak cocok atau mengandung karakter yang tidak didukung oleh berkas konfigurasi.'
    done
    unset CONFIRM
  elif [[ "$PASSWORD_MODE" != otomatis ]]; then fail 'Pilih otomatis atau sendiri.';fi
  RAM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
  EXISTING_SWAP=$(awk '/SwapTotal/ {print int($2/1024)}' /proc/meminfo)
  SWAP_RECOMMEND=0
  if (( EXISTING_SWAP == 0 && RAM_MB < 8192 )); then
    SWAP_RECOMMEND=2;(( RAM_MB >= 2048 )) || SWAP_RECOMMEND=4
    echo "RAM $RAM_MB MB. Rekomendasi swap $SWAP_RECOMMEND GB sebagai cadangan; lebih lambat dari RAM dan tidak memperbesar batas container."
  else echo "RAM $RAM_MB MB; swap yang sudah ada dipertahankan.";fi
  SWAP_CHOICE=${AGEN_SWAP_GB:-$(ask 'Tambahkan swap (0=tidak, 2/4/8 GB)' '0')}
  bash "$DIR/agen-swap.sh" "$SWAP_CHOICE" || fail 'Persiapan swap gagal. Data aplikasi tetap tersimpan.'
  HARNESS_MODE=$(ask 'Resource: bawaan (ringan) atau harness (CLI asli)' 'bawaan')
  APP_LIMIT=800m
  if [[ "$HARNESS_MODE" == harness ]]; then
    (( RAM_MB >= 2560 )) || fail 'Harness asli memerlukan minimal 2,5 GB RAM fisik. Pilih bawaan untuk VPS kecil.'
    APP_LIMIT=2g
  elif [[ "$HARNESS_MODE" != bawaan ]]; then fail 'Pilih bawaan atau harness.';fi
  umask 077
  cat > "$DIR/.env" <<EOF
WEB_PASSWORD=$PW
WEB_PORT=$PORT
PUBLIC_IP=$IP
TZ=Asia/Jakarta
LLM_BACKEND=$BACKEND
COMPATIBLE_BASE=http://router:20128/v1
COMPATIBLE_KEY=
MODEL=$INITIAL_MODEL
TOOL_MODE=text
NUM_CTX=4096
CHROMIUM=0
AGEN_AI_PROFILE=$PROFILE
AGEN_MEM_LIMIT=$APP_LIMIT
ROUTER_MEM_LIMIT=256m
NINE_ROUTER_IMAGE=agenmini-gateway:local
EOF
  chmod 600 "$DIR/.env"
else
  echo "Pengaturan dan data lama dipertahankan."
fi
# Remember the host account that owns CLI logins when setup is run through sudo.
if [[ ! -f "$DIR/data/host-owner-home" ]]; then
  HOST_ACCOUNT_HOME="${AGEN_HOST_HOME:-}"
  if [[ -z "$HOST_ACCOUNT_HOME" && -n "${SUDO_USER:-}" && "$SUDO_USER" != root ]]; then HOST_ACCOUNT_HOME=$(getent passwd "$SUDO_USER" | cut -d: -f6); fi
  printf '%s\n' "${HOST_ACCOUNT_HOME:-$HOME}" > "$DIR/data/host-owner-home"
  chmod 600 "$DIR/data/host-owner-home"
fi
get_env() { sed -n "s/^$1=//p" "$DIR/.env" | head -1; }
[[ $(get_env LLM_BACKEND) =~ ^(compatible|router|local|freellmapi|online|auto)$ ]] || fail "Instalasi lama memakai backend lain. Ganti backend lewat web dahulu; pemasang ini khusus mode tanpa Ollama."
if ! grep -q '^ROUTER_JWT_SECRET=.' "$DIR/.env"; then
  printf '\nROUTER_JWT_SECRET=%s\n' "$(openssl rand -hex 32)" >> "$DIR/.env"
fi
# Migrate only the previously managed upstream image. Preserve custom images.
if [[ $(get_env NINE_ROUTER_IMAGE) == decolua/9router:* || $(get_env NINE_ROUTER_IMAGE) == decolua/9router@* || $(get_env NINE_ROUTER_IMAGE) == luqmenul/9router-go:* || $(get_env NINE_ROUTER_IMAGE) == luqmenul/9router-go@* ]]; then
  python3 "$DIR/router-backup.py" "$DIR/data/backup" || fail "Backup database router gagal; migrasi dibatalkan."
  sed -i 's|^NINE_ROUTER_IMAGE=.*|NINE_ROUTER_IMAGE=agenmini-gateway:local|' "$DIR/.env"
  sed -i 's|^ROUTER_MEM_LIMIT=768m$|ROUTER_MEM_LIMIT=256m|' "$DIR/.env"
fi
# Optional FreeLLMAPI uses an internal account, never a public setup page.
for setting in FREELLMAPI_ENCRYPTION_KEY FREELLMAPI_ADMIN_PASSWORD; do
  if ! grep -q "^$setting=." "$DIR/.env"; then
    printf '\n%s=%s\n' "$setting" "$(openssl rand -hex 32)" >> "$DIR/.env"
  fi
done
mkdir -p "$DIR/data"
chmod 600 "$DIR/.env"
step "4/5 Membangun dan menyalakan"
cd "$DIR"
if [[ $(get_env NINE_ROUTER_IMAGE) == agenmini-gateway:local ]]; then
  mkdir -p gateway/bin
  if [[ "${AGEN_INSTALLER_TEST_CONTAINER:-}" == 1 && -f /.dockerenv ]]; then
    printf 'disposable installer fixture\n' > gateway/bin/agenmini-gateway
  else
    case "$(uname -m)" in x86_64) GATEWAY_ARCH=amd64 ;; aarch64|arm64) GATEWAY_ARCH=arm64 ;; *) fail 'Arsitektur gateway tidak didukung.' ;; esac
    GATEWAY_ASSET="agenmini-gateway-linux-$GATEWAY_ARCH"
    GATEWAY_RELEASE="https://github.com/Zwart04/agenmini/releases/download/v__VERSI__"
    echo "Mengunduh gateway v__VERSI__ ($GATEWAY_ARCH), memeriksa SHA256 sebelum mengganti binary."
    curl -fL --retry 3 "$GATEWAY_RELEASE/$GATEWAY_ASSET" -o "$TMP/$GATEWAY_ASSET" || fail "Asset gateway belum tersedia: $GATEWAY_RELEASE/$GATEWAY_ASSET. Data lama tetap disimpan; gunakan pemasang release lengkap terbaru."
    curl -fL --retry 3 "$GATEWAY_RELEASE/$GATEWAY_ASSET.sha256" -o "$TMP/$GATEWAY_ASSET.sha256" || fail 'Checksum gateway belum tersedia; binary lama dipertahankan.'
    EXPECTED=$(awk -v name="$GATEWAY_ASSET" 'NF == 2 && $2 == name {print $1}' "$TMP/$GATEWAY_ASSET.sha256")
    [[ "$EXPECTED" =~ ^[0-9a-fA-F]{64}$ ]] && [[ "$(sha256sum "$TMP/$GATEWAY_ASSET" | cut -d' ' -f1)" == "${EXPECTED,,}" ]] || fail 'Checksum gateway gagal; binary lama dipertahankan.'
    install -m 755 "$TMP/$GATEWAY_ASSET" gateway/bin/agenmini-gateway.new
    mv gateway/bin/agenmini-gateway.new gateway/bin/agenmini-gateway
    chmod 755 gateway/bin/agenmini-gateway
  fi
  docker compose -f docker-compose.standalone.yml --profile router build router
fi
rm -f data/maintenance
docker compose -f docker-compose.standalone.yml --profile router config --quiet
docker compose -f docker-compose.standalone.yml up -d --build agen
ACTIVE_MODE=$(docker compose -f docker-compose.standalone.yml exec -T agen python -c 'from app import db; print(db.setting("llm_backend"))' 2>/dev/null || true)
# Reconcile the full DB plan (bots and conversations), not only the global engine.
# Readiness can briefly lag container creation; wait below before asking the supervisor.
if [[ "$ACTIVE_MODE" == local ]]; then
  docker compose -f docker-compose.standalone.yml exec -T agen python -c 'from app import db; db.set_setting("local_model_id", db.setting("local_model_id") or "qwen35-08b")'
fi
# "Both" installs the optional FreeLLMAPI image without running an idle second router.
if [[ "${PROFILE:-}" == both ]]; then
  docker compose -f docker-compose.standalone.yml --profile free pull freellmapi
fi
echo reconcile > data/runtime-request
if command -v systemctl >/dev/null; then
  cat > /etc/systemd/system/agenmini-supervisor.service <<EOF
[Unit]
Description=Agen Mini runtime and release supervisor
After=docker.service network-online.target
[Service]
Type=oneshot
TimeoutStartSec=1800
ExecStart=/bin/bash /opt/agenmini/agen-supervisor.sh
EOF
  cat > /etc/systemd/system/agenmini-supervisor.timer <<EOF
[Unit]
Description=Check Agen Mini runtime requests
[Timer]
OnBootSec=30s
OnUnitActiveSec=30s
[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now agenmini-supervisor.timer
fi
step "5/5 Menunggu aplikasi siap"
PORT=$(get_env WEB_PORT)
READY=0
for _ in $(seq 1 90); do
  if curl -fkSs --max-time 3 "https://127.0.0.1:$PORT/sehat" >/dev/null 2>&1; then READY=1; break; fi
  sleep 2
done
[[ $READY == 1 ]] || { docker compose -f docker-compose.standalone.yml --profile router logs --tail 60; fail "Agen belum sehat. Periksa log di atas."; }
# Prepare only the services required by the saved configuration.
# Run synchronously so installer failures cannot be reported as successful.
bash "$DIR/agen-supervisor.sh"
IP=$(get_env PUBLIC_IP)
SUFFIX=""; [[ "$PORT" == 443 ]] || SUFFIX=":$PORT"
printf '\nTERPASANG\nWeb Agen Mini: https://%s%s\n' "$IP" "$SUFFIX"
if [[ -n "${PW:-}" ]]; then printf 'Kata sandi web: %s\n' "$PW"; else echo "Gunakan kata sandi lama; reset dengan: agen sandi"; fi
printf '\nBuka port TCP %s di firewall panel VPS.\n' "$PORT"
echo "Buka Koneksi > AI untuk setup provider/model. Komponen lain dipasang saat dipilih."
echo "Login provider atau masukkan API key provider langsung di menu tersebut, lalu pilih model."
echo "Mode lokal tanpa Ollama juga tersedia di menu yang sama; unduhan model dilakukan saat dipilih."
echo "MCP: Koneksi > MCP | skill: Pengaturan > Skill | bot: Workspace | update: Pengaturan > Update"
echo "Lokasi: /opt/agenmini | status: agen status | log: agen log"
exit 0
__ARSIP_DI_BAWAH__
