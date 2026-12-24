# A throw-away machine that looks enough like the printer: Python 3.11,
# busybox, dash as sh, bash, curl, wget and start-stop-daemon. Not
# busybox-static: its shell ignores the PATH for its own commands, so the
# reboot of the tests would be a real one. The printer's busybox does not.
FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 bash curl wget busybox procps ca-certificates \
 && rm -rf /var/lib/apt/lists/*
