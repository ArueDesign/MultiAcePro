# A throw-away machine that looks enough like the printer: Python 3.11,
# busybox, dash as sh, bash, curl, wget and start-stop-daemon.
FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 bash curl wget busybox-static procps ca-certificates \
 && rm -rf /var/lib/apt/lists/*
