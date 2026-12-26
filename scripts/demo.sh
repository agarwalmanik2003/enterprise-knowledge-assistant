#!/bin/sh
# Offline demonstration. No model, credentials, database or running services needed.
set -eu
cd "$(dirname "$0")/.."
unset RUN_GROQ_INTEGRATION RUN_GROQ_QUALITY RUN_PHASE12_LIVE
export HF_HUB_OFFLINE=1
.venv/bin/python -m evaluation.agentic
cat evaluation/results.json
.venv/bin/python -m unittest -v tests.test_final_ui
