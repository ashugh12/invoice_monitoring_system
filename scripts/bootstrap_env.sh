#!/usr/bin/env bash
# Creates env/*.env from env/*.env.example with freshly generated passwords and tokens.
# Run once after cloning. Existing env files are never overwritten.
#
#   ./scripts/bootstrap_env.sh            # LLM_MODE=ollama: open-source models (default)
#   ./scripts/bootstrap_env.sh mock       # offline mode, no model needed (used by CI)
#   ./scripts/bootstrap_env.sh bedrock    # AWS Bedrock (add AWS keys and Bedrock model ids afterwards)
set -euo pipefail
cd "$(dirname "$0")/.."

MODE="${1:-ollama}"
case "$MODE" in ollama|bedrock|mock) ;; *) echo "usage: $0 [ollama|mock|bedrock]" >&2; exit 2 ;; esac

templates=(env/postgres.env.example env/agent.env.example env/mock-erp.env.example env/streamlit-ui.env.example)
existing=0
for t in "${templates[@]}"; do [ -f "${t%.example}" ] && existing=$((existing + 1)); done
if [ "$existing" -eq "${#templates[@]}" ]; then
  echo "env files already exist; nothing to do (delete env/*.env to regenerate)."
elif [ "$existing" -gt 0 ]; then
  echo "some env files exist and others do not; passwords would not match. Remove env/*.env and re-run." >&2
  exit 1
else
  secret() { head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
  POSTGRES_PASSWORD=$(secret); AGENT_DB_PASSWORD=$(secret); ERP_DB_PASSWORD=$(secret)
  UI_DB_PASSWORD=$(secret); A2A_SHARED_TOKEN=$(secret); AGENT_API_TOKEN=$(secret)
  for t in "${templates[@]}"; do
    out="${t%.example}"
    sed -e "s|__POSTGRES_PASSWORD__|${POSTGRES_PASSWORD}|g" \
        -e "s|__AGENT_DB_PASSWORD__|${AGENT_DB_PASSWORD}|g" \
        -e "s|__ERP_DB_PASSWORD__|${ERP_DB_PASSWORD}|g" \
        -e "s|__UI_DB_PASSWORD__|${UI_DB_PASSWORD}|g" \
        -e "s|__A2A_SHARED_TOKEN__|${A2A_SHARED_TOKEN}|g" \
        -e "s|__AGENT_API_TOKEN__|${AGENT_API_TOKEN}|g" \
        -e "s|__LLM_MODE__|${MODE}|g" "$t" > "$out"
    chmod 600 "$out"
    echo "created $out"
  done
fi

# The incoming folder is bind-mounted into the agent container, which runs as uid 10001.
# Make it writable so processed files can be moved to the archive volume (dev convenience).
mkdir -p data/incoming
chmod 0777 data/incoming
chmod +x db/init/*.sh scripts/*.sh 2>/dev/null || true

echo
case "$MODE" in
  ollama)
    echo "Open-source models. Either run Ollama on this machine (recommended on a Mac):"
    echo "  1. install it from https://ollama.com"
    echo "  2. ollama pull qwen2.5:7b && ollama pull bge-m3"
    echo "  3. docker compose up --build -d"
    echo "or let Compose run the model server too (Linux / lab VM):"
    echo "  docker compose -f compose.yaml -f compose.ollama.yaml up --build -d" ;;
  mock)
    echo "Offline mode: no model needed. Start the stack with:"
    echo "  docker compose up --build -d" ;;
  bedrock)
    echo "Put your AWS credentials and the Bedrock MODEL_* ids in env/agent.env, then run:"
    echo "  docker compose up --build -d" ;;
esac
