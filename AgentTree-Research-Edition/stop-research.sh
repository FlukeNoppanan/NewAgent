#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
context=${RESEARCH_DOCKER_CONTEXT:-desktop-linux}
docker --context "$context" compose --project-name agenttree-research-edition --env-file .env stop
