#!/bin/sh
# Wait for the edge service, then open the kiosk in system Chromium. No Electron.
set -eu
URL="${GV_KIOSK_URL:-http://127.0.0.1:8000/}"
HEALTH="${URL%/}/local/health"
WAIT="${GV_KIOSK_WAIT_SECONDS:-120}"

# Exact loopback host and port, optional path; no userinfo ("@"), query or fragment.
if ! printf '%s\n' "$URL" | grep -Eqx 'http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}(/[A-Za-z0-9._~/-]*)?'; then
  echo "kiosk: refusing non-loopback URL $URL" >&2; exit 2
fi
i=0
until curl -fsS -o /dev/null "$HEALTH"; do
  i=$((i + 1))
  [ "$i" -ge "$WAIT" ] && { echo "kiosk: $HEALTH not ready after ${WAIT}s" >&2; exit 1; }
  sleep 1
done

BROWSER="${GV_KIOSK_BROWSER:-$(command -v chromium || command -v chromium-browser || true)}"
[ -n "$BROWSER" ] || { echo "kiosk: system Chromium not found" >&2; exit 1; }
[ "${GV_KIOSK_DRY_RUN:-0}" = 1 ] && { echo "$BROWSER --kiosk ... $URL"; exit 0; }
exec "$BROWSER" --kiosk --noerrdialogs --disable-infobars --no-first-run \
  --disable-session-crashed-bubble --disable-translate --password-store=basic "$URL"
