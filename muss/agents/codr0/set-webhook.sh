#!/bin/bash
# Set Telegram webhooks for tg1 and uac from .env, without printing tokens.
# Run on the server, in /srv/muse-team/agents/codr0
set -e
cd /srv/muse-team/agents/codr0
set -a
source .env
set +a

echo "== tg1 =="
curl -s -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/setWebhook" \
  -H 'Content-Type: application/json' \
  -d "{\"url\": \"https://0m.ykno.ir/tg1/\", \"secret_token\": \"${TELEGRAM_WEBHOOK_SECRET}\", \"allowed_updates\": [\"message\", \"callback_query\"]}"
echo
curl -s "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getWebhookInfo"
echo

echo "== uac =="
curl -s -X POST "https://api.telegram.org/bot${UAC_BOT_TOKEN}/setWebhook" \
  -H 'Content-Type: application/json' \
  -d "{\"url\": \"https://0m.ykno.ir/uac/\", \"secret_token\": \"${UAC_WEBHOOK_SECRET}\", \"allowed_updates\": [\"message\", \"callback_query\"]}"
echo
curl -s "https://api.telegram.org/bot${UAC_BOT_TOKEN}/getWebhookInfo"
echo
