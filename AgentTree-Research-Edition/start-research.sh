#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ ! -f .env ]]; then
  umask 077
  python3 - <<'PY'
from pathlib import Path
import base64,secrets
p=Path('.env');p.write_text(Path('.env.example').read_text()+f'\nRESEARCH_DB_PASSWORD={secrets.token_hex(24)}\nRESEARCH_ADMIN_PASSWORD={secrets.token_urlsafe(24)}\nRESEARCH_ENCRYPTION_KEY={base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()}\n')
PY
fi
if [[ ! -d studio/frontend/node_modules ]]; then
  (cd studio/frontend && npm ci --no-audit --no-fund)
fi
(cd studio/frontend && npm run build)
context=${RESEARCH_DOCKER_CONTEXT:-desktop-linux}
docker --context "$context" compose --project-name agenttree-research-edition --env-file .env up -d --build --wait
printf 'Research Edition is ready. Open the local frontend port configured in .env.\n'
