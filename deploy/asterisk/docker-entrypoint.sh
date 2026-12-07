#!/bin/sh
# Render the Rakshak Guardian config into /etc/asterisk, make a self-signed TLS certificate for the
# browser phone (wss) if there is none, and open the shared folders to the backend containers.
set -eu
: "${ARI_USER:=rakshak}"
missing=""
for v in ARI_PASSWORD SIP_1001_PASSWORD SIP_1002_PASSWORD SIP_1003_PASSWORD SIP_2001_PASSWORD; do
    eval "val=\${$v:-}"
    [ -n "$val" ] || missing="$missing $v"
done
if [ -n "$missing" ]; then
    echo "Set these in .env (see .env.example, voice section):$missing" >&2
    exit 1
fi
export ARI_USER ASTERISK_EXTERNAL_IP="${ASTERISK_EXTERNAL_IP:-}"
VARS='$ARI_USER $ARI_PASSWORD $SIP_1001_PASSWORD $SIP_1002_PASSWORD $SIP_1003_PASSWORD $SIP_2001_PASSWORD $ASTERISK_EXTERNAL_IP'
for f in /etc/asterisk-rakshak/*; do
    name=$(basename "$f")
    case "$name" in
        *.tmpl) envsubst "$VARS" < "$f" > "/etc/asterisk/${name%.tmpl}" ;;  # only our variables, not ${EXTEN}
        *) cp "$f" "/etc/asterisk/$name" ;;
    esac
done
if [ -z "$ASTERISK_EXTERNAL_IP" ]; then  # no LAN IP given: leave the NAT settings out
    sed -i '/^external_\(media\|signaling\)_address=$/d; /^media_address=$/d' /etc/asterisk/pjsip.conf
fi
mkdir -p /etc/asterisk/keys
if [ ! -s /etc/asterisk/keys/asterisk.crt ]; then
    san="DNS:localhost,IP:127.0.0.1${ASTERISK_EXTERNAL_IP:+,IP:$ASTERISK_EXTERNAL_IP}"
    openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=rakshak-asterisk" -addext "subjectAltName=$san" \
        -keyout /etc/asterisk/keys/asterisk.key -out /etc/asterisk/keys/asterisk.crt 2>/dev/null
    echo "Created a self-signed certificate for wss (accept it once in the browser: https://localhost:8089/ws)"
fi
chown -R asterisk:asterisk /etc/asterisk/keys
mkdir -p /var/spool/asterisk/recording  # ARI recordings of callers' answers (not created by the package)
chown -R asterisk:asterisk /var/spool/asterisk
# Shared with the backend / worker (uid 10001): calls recorded while it was down, and the voice prompts.
mkdir -p /var/spool/rakshak /usr/share/asterisk/sounds/rakshak
chmod 0777 /var/spool/rakshak /usr/share/asterisk/sounds/rakshak
umask 0000
exec "$@"
