#!/bin/sh
# Certbot deploy hook for the added Aliyun certificate only.
set -eu
if [ "${RENEWED_LINEAGE:-}" = /etc/letsencrypt/live/captae-techsync ]; then
    /usr/sbin/nginx -t
    /bin/systemctl reload nginx
fi
