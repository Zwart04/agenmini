FROM rust:1-trixie AS native-build
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY native ./native
RUN cargo build --workspace --release --locked --bins -j 1 \
 && mkdir /payload \
 && install -m 755 target/release/agenmini-oauth target/release/agenmini-acp target/release/agenmini-chat target/release/agenmini-telegram /payload/

FROM python:3.12-slim-trixie
COPY --from=native-build /payload/ /usr/local/libexec/agenmini/
ENV AGENMINI_TEAM_CHAT_ENGINE=loopback AGENMINI_TELEGRAM_ENGINE=native

# CHROMIUM=0 untuk image lebih kecil (±400 MB lebih hemat disk); browser cadangan jadi tidak ada.
ARG CHROMIUM=1
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data TZ=Asia/Jakarta \
    LIGHTPANDA_DISABLE_TELEMETRY=true PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl openssl tzdata jq procps tini git nodejs npm \
    $( [ "$CHROMIUM" = "1" ] && echo chromium fonts-liberation fonts-noto-color-emoji ) \
 && rm -rf /var/lib/apt/lists/*

# Optional browser: only fetch an asset with an upstream SHA256 digest. The
# nightly tag moves; a metadata/download race must never install the wrong bytes.
RUN name="lightpanda-$(uname -m)-linux" \
 && (curl -fsSL --retry 3 https://api.github.com/repos/lightpanda-io/browser/releases/tags/nightly -o /tmp/browser-release \
     && digest=$(jq -er --arg n "$name" '.assets[] | select(.name == $n) | .digest | select(test("^sha256:[0-9a-f]{64}$"))' /tmp/browser-release) \
     && curl -fsSL --retry 3 "https://github.com/lightpanda-io/browser/releases/download/nightly/$name" -o /tmp/browser \
     && printf '%s  /tmp/browser\n' "${digest#sha256:}" | sha256sum -c - \
     && install -m 755 /tmp/browser /usr/local/bin/lightpanda \
     || echo 'PERINGATAN: Lightpanda tidak terpasang'); rm -f /tmp/browser /tmp/browser-release

# User 'kerja': semua perintah/Python/browser dari agen berjalan sebagai user ini
RUN groupadd -g 1001 kerja && useradd -u 1001 -g 1001 -M -d /data/ruang-kerja -s /bin/bash kerja

COPY requirements.lock /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

COPY app /app/app
COPY frontend /app/frontend
WORKDIR /app

HEALTHCHECK --interval=60s --timeout=10s --start-period=30s \
  CMD curl -fsk https://127.0.0.1:8443/sehat || curl -fs http://127.0.0.1:8443/sehat || exit 1

ENTRYPOINT ["tini", "--"]
CMD ["python", "-m", "app.main"]
