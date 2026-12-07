# Asterisk 20 for Rakshak Guardian (docs/ASTERISK_SETUP.md). Ubuntu 24.04 ships Asterisk 20 LTS.
FROM ubuntu:24.04
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        asterisk asterisk-modules asterisk-core-sounds-en-gsm gettext-base openssl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY conf/ /etc/asterisk-rakshak/
COPY golden-hour-fallback.conf /etc/asterisk-rakshak/golden-hour-fallback.conf
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh
# SIP (UDP + TCP), ARI / HTTP, WebSocket over TLS for the browser phone, RTP media
EXPOSE 5060/udp 5060/tcp 8088/tcp 8089/tcp 10000-10100/udp
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD asterisk -rx "core show uptime" | grep -q "System uptime" || exit 1
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["asterisk", "-f", "-U", "asterisk", "-G", "asterisk"]
