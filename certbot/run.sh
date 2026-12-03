#!/bin/sh
# Issues and renews the HTTPS certificate for PUBLIC_HOSTNAME via Cloudflare DNS.
# Does nothing when PUBLIC_HOSTNAME or CLOUDFLARE_API_TOKEN is empty (plain-HTTP setup).
trap 'exit 0' TERM INT

if [ -z "$PUBLIC_HOSTNAME" ] || [ -z "$CLOUDFLARE_API_TOKEN" ]; then
  echo "HTTPS not configured (PUBLIC_HOSTNAME / CLOUDFLARE_API_TOKEN empty): nothing to do."
  while :; do sleep 86400 & wait $!; done
fi

umask 077
printf 'dns_cloudflare_api_token = %s\n' "$CLOUDFLARE_API_TOKEN" > /tmp/cloudflare.ini

while :; do
  # Issues the certificate if missing; otherwise renews it once it is within 30 days of expiry.
  if certbot certonly --non-interactive --agree-tos --register-unsafely-without-email \
       --keep-until-expiring --dns-cloudflare --dns-cloudflare-credentials /tmp/cloudflare.ini \
       --dns-cloudflare-propagation-seconds 30 -d "$PUBLIC_HOSTNAME"; then
    echo "certificate for $PUBLIC_HOSTNAME is up to date"
  else
    echo "certificate request for $PUBLIC_HOSTNAME failed; retrying in 1 h"
    sleep 3600 & wait $!
    continue
  fi
  sleep 43200 & wait $!
done
