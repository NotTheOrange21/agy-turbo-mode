#!/usr/bin/env bash
set -euo pipefail

# Install or update the turbo-mode Antigravity (agy) plugin on macOS / Linux.
# Usage:
#   ./install.sh
#   ./install.sh https://github.com/NotTheOrange21/agy-turbo-mode.git

REPO_URL="${1:-}"
PLUGINS_ROOT="${HOME}/.gemini/config/plugins"
TARGET_DIR="${PLUGINS_ROOT}/turbo-mode"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TMP_DIR=""

cleanup() {
  if [[ -n "${TMP_DIR}" && -d "${TMP_DIR}" ]]; then
    rm -rf "${TMP_DIR}"
  fi
}
trap cleanup EXIT

if [[ -n "${REPO_URL}" || ! -f "${SCRIPT_DIR}/plugin.json" ]]; then
  if [[ -z "${REPO_URL}" ]]; then
    echo "[turbo-mode] Error: plugin.json not found locally. Pass a GitHub repo URL as argument." >&2
    exit 1
  fi
  TMP_DIR="$(mktemp -d)"
  echo "[turbo-mode] Cloning ${REPO_URL} ..."
  git clone --depth 1 "${REPO_URL}" "${TMP_DIR}"
  SOURCE_DIR="${TMP_DIR}"
else
  SOURCE_DIR="${SCRIPT_DIR}"
fi

mkdir -p "${PLUGINS_ROOT}"

EXISTING_STATE=""
if [[ -f "${TARGET_DIR}/state.json" ]]; then
  EXISTING_STATE="$(cat "${TARGET_DIR}/state.json")"
fi

if command -v agy >/dev/null 2>&1; then
  echo "[turbo-mode] Installing via agy plugin install ..."
  agy plugin install "${SOURCE_DIR}"
else
  echo "[turbo-mode] Installing to ${TARGET_DIR} ..."
  mkdir -p "${TARGET_DIR}"
  for item in plugin.json hooks.json README.md LICENSE assets scripts skills; do
    if [[ -e "${SOURCE_DIR}/${item}" ]]; then
      rm -rf "${TARGET_DIR:?}/${item}"
      cp -R "${SOURCE_DIR}/${item}" "${TARGET_DIR}/${item}"
    fi
  done
fi

if [[ -n "${EXISTING_STATE}" && -d "${TARGET_DIR}" ]]; then
  printf '%s\n' "${EXISTING_STATE}" > "${TARGET_DIR}/state.json"
fi

if command -v agy >/dev/null 2>&1 && [[ -d "${TARGET_DIR}" ]]; then
  echo "[turbo-mode] Validating plugin ..."
  agy plugin validate --strict "${TARGET_DIR}" || true
fi

if [[ -f "${TARGET_DIR}/scripts/turbo_ctl.py" ]]; then
  if command -v python3 >/dev/null 2>&1; then
    python3 "${TARGET_DIR}/scripts/turbo_ctl.py" status
  elif command -v python >/dev/null 2>&1; then
    python "${TARGET_DIR}/scripts/turbo_ctl.py" status
  fi
fi

echo "[turbo-mode] Done! Use /turbo eco|fast|max|nuke, /turbo limit <N>, /turbo status, or /turbo off."
