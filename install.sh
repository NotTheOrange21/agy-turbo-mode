#!/usr/bin/env bash
set -euo pipefail

# Install or update the turbo-mode Antigravity (agy) plugin on macOS / Linux.
# Usage:
#   ./install.sh
#   ./install.sh https://github.com/NotTheOrange21/agy-turbo-mode.git
#   ./install.sh --help

usage() {
  cat <<'EOF'
Usage:
  ./install.sh [repo-url]
  ./install.sh --help

Install or update the turbo-mode Antigravity (agy) plugin on macOS / Linux.
EOF
}

REPO_URL=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      if [[ $# -gt 1 ]]; then
        echo "[turbo-mode] Error: too many arguments." >&2
        usage >&2
        exit 2
      fi
      if [[ $# -eq 1 ]]; then
        REPO_URL="$1"
        shift
      fi
      break
      ;;
    -*)
      echo "[turbo-mode] Error: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [[ -n "${REPO_URL}" ]]; then
        echo "[turbo-mode] Error: unexpected extra argument: $1" >&2
        usage >&2
        exit 2
      fi
      REPO_URL="$1"
      shift
      ;;
  esac
done

PLUGINS_ROOT="${HOME}/.gemini/config/plugins"
TARGET_DIR="${PLUGINS_ROOT}/turbo-mode"
SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" ]]; then
  SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
fi

TMP_DIR=""
BACKUP_DIR=""

cleanup() {
  if [[ -n "${TMP_DIR}" && -d "${TMP_DIR}" ]]; then
    rm -rf -- "${TMP_DIR}"
  fi
  if [[ -n "${BACKUP_DIR}" && -d "${BACKUP_DIR}" ]]; then
    rm -rf -- "${BACKUP_DIR}"
  fi
}
trap cleanup EXIT

canonical_dir() {
  local d="$1"
  if [[ -d "${d}" ]]; then
    (cd -- "${d}" && pwd -P)
    return 0
  fi
  local parent base
  parent="$(dirname -- "${d}")"
  base="$(basename -- "${d}")"
  if [[ -d "${parent}" ]]; then
    printf '%s/%s\n' "$(cd -- "${parent}" && pwd -P)" "${base}"
  else
    printf '%s\n' "${d}"
  fi
}

write_file_atomic() {
  local src="$1"
  local dst="$2"
  local dst_dir tmp_file
  dst_dir="$(dirname -- "${dst}")"
  mkdir -p "${dst_dir}"
  tmp_file="$(mktemp "${dst_dir}/.$(basename -- "${dst}").tmp.XXXXXX")"
  if cp -- "${src}" "${tmp_file}" && mv -f -- "${tmp_file}" "${dst}"; then
    return 0
  fi
  rm -f -- "${tmp_file}"
  return 1
}

find_python3() {
  local candidate
  for candidate in python3 python; do
    if command -v "${candidate}" >/dev/null 2>&1; then
      if "${candidate}" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1; then
        printf '%s\n' "${candidate}"
        return 0
      fi
    fi
  done
  return 1
}

if [[ -n "${REPO_URL}" || -z "${SCRIPT_DIR}" || ! -f "${SCRIPT_DIR}/plugin.json" ]]; then
  if [[ -z "${REPO_URL}" ]]; then
    echo "[turbo-mode] Error: plugin.json not found locally. Pass a GitHub repo URL as argument." >&2
    usage >&2
    exit 1
  fi
  if ! command -v git >/dev/null 2>&1; then
    echo "[turbo-mode] Error: git is required to clone ${REPO_URL}, but was not found on PATH." >&2
    exit 1
  fi
  TMP_DIR="$(mktemp -d)"
  echo "[turbo-mode] Cloning ${REPO_URL} ..."
  git clone --depth 1 -- "${REPO_URL}" "${TMP_DIR}"
  SOURCE_DIR="${TMP_DIR}"
else
  SOURCE_DIR="${SCRIPT_DIR}"
fi

if [[ ! -f "${SOURCE_DIR}/plugin.json" ]]; then
  echo "[turbo-mode] Error: invalid plugin source directory (plugin.json not found): ${SOURCE_DIR}" >&2
  exit 1
fi

mkdir -p "${PLUGINS_ROOT}"

CANON_SOURCE="$(canonical_dir "${SOURCE_DIR}")"
CANON_TARGET="$(canonical_dir "${TARGET_DIR}")"
IS_SELF_INSTALL=0
if [[ "${CANON_SOURCE}" == "${CANON_TARGET}" ]]; then
  IS_SELF_INSTALL=1
fi

STATE_FILE="${TARGET_DIR}/state.json"
RULES_FILE="${TARGET_DIR}/rules/AGENTS.md"
HAS_STATE_BACKUP=0
HAS_RULE_BACKUP=0

if [[ "${IS_SELF_INSTALL}" -eq 0 ]]; then
  if [[ -f "${STATE_FILE}" || -f "${RULES_FILE}" ]]; then
    BACKUP_DIR="$(mktemp -d)"
    if [[ -f "${STATE_FILE}" ]]; then
      cp -- "${STATE_FILE}" "${BACKUP_DIR}/state.json"
      HAS_STATE_BACKUP=1
    fi
    if [[ -f "${RULES_FILE}" ]]; then
      cp -- "${RULES_FILE}" "${BACKUP_DIR}/AGENTS.md"
      HAS_RULE_BACKUP=1
    fi
  fi
fi

if [[ "${IS_SELF_INSTALL}" -eq 1 ]]; then
  echo "[turbo-mode] Source is already at ${TARGET_DIR}; skipping reinstall."
elif command -v agy >/dev/null 2>&1; then
  echo "[turbo-mode] Installing via agy plugin install ..."
  agy plugin install "${SOURCE_DIR}"
else
  echo "[turbo-mode] Installing to ${TARGET_DIR} ..."
  mkdir -p "${TARGET_DIR}"
  for item in plugin.json hooks.json README.md README.zh-CN.md LICENSE assets scripts skills; do
    if [[ -e "${SOURCE_DIR}/${item}" ]]; then
      rm -rf -- "${TARGET_DIR:?}/${item}"
      cp -R -- "${SOURCE_DIR}/${item}" "${TARGET_DIR}/${item}"
      if [[ "${item}" == "scripts" ]]; then
        find "${TARGET_DIR}/scripts" -depth -type d -name "__pycache__" -exec rm -rf -- {} +
        find "${TARGET_DIR}/scripts" -type f \( -name "*.pyc" -o -name "*.pyo" \) -exec rm -f -- {} +
      fi
    fi
  done
fi

if [[ "${IS_SELF_INSTALL}" -eq 0 && -d "${TARGET_DIR}" ]]; then
  if [[ "${HAS_STATE_BACKUP}" -eq 1 ]]; then
    write_file_atomic "${BACKUP_DIR}/state.json" "${STATE_FILE}"
  fi
  if [[ "${HAS_RULE_BACKUP}" -eq 1 ]]; then
    write_file_atomic "${BACKUP_DIR}/AGENTS.md" "${RULES_FILE}"
  fi
fi

if command -v agy >/dev/null 2>&1 && [[ -d "${TARGET_DIR}" ]]; then
  echo "[turbo-mode] Validating plugin ..."
  if ! agy plugin validate --strict "${TARGET_DIR}"; then
    echo "[turbo-mode] Warning: 'agy plugin validate --strict' failed." >&2
  fi
fi

if [[ -f "${TARGET_DIR}/scripts/turbo_ctl.py" ]]; then
  PY_BIN="$(find_python3 || true)"
  if [[ -n "${PY_BIN}" ]]; then
    if [[ -f "${STATE_FILE}" && ! -f "${RULES_FILE}" ]]; then
      if ! "${PY_BIN}" "${TARGET_DIR}/scripts/turbo_ctl.py" sync; then
        echo "[turbo-mode] Warning: 'turbo_ctl.py sync' failed." >&2
      fi
    fi
    if ! "${PY_BIN}" "${TARGET_DIR}/scripts/turbo_ctl.py" status; then
      echo "[turbo-mode] Warning: 'turbo_ctl.py status' failed." >&2
    fi
  else
    echo "[turbo-mode] Warning: Python 3.8+ not found (checked python3, python). Install Python 3.8+ for /turbo commands and PreInvocation hooks." >&2
  fi
fi

echo "[turbo-mode] Done! Use /turbo eco|fast|max|nuke, /turbo-<preset>, /turbo limit <N>, /turbo lang <en|zh>, /turbo status, or /turbo off."
