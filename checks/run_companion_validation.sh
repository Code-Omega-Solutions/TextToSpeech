#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/.." && pwd)"
cd "$repo_root"
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin${PATH:+:$PATH}"

if ! command -v zsh >/dev/null 2>&1; then
  printf '%s\n' "zsh unavailable; skipping native recreation tests" >&2
  exit 0
fi

zsh backend/deployment/test_prototype_recreation.zsh
