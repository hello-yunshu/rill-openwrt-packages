#!/usr/bin/env bash
# Wait until a pull request's required checks pass (mergeStateStatus=CLEAN).
# Fail fast when any check reports a failure instead of polling the full
# timeout, so a broken PR is reported immediately with the failing checks.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  echo "usage: $0 <pr-number> [attempts]" >&2
  exit 2
fi

pr="$1"
attempts="${2:-80}"
state=""

for _ in $(seq 1 "${attempts}"); do
  state="$(gh pr view "${pr}" --repo "${GITHUB_REPOSITORY}" --json mergeStateStatus --jq .mergeStateStatus)"
  checks="$(gh pr checks "${pr}" --repo "${GITHUB_REPOSITORY}" --json name,bucket 2>/dev/null || true)"
  if [ -z "${checks}" ]; then
    checks="[]"
  fi
  failed="$(jq -r 'if type == "array" then .[] | select(.bucket == "fail") | .name else empty end' <<<"${checks}")"
  if [ -n "${failed}" ]; then
    echo "::error::PR #${pr} 检查失败：$(printf '%s\n' "${failed}" | paste -sd ',' -)"
    exit 1
  fi
  case "${state}" in
    CLEAN) break ;;
    BEHIND) gh pr update-branch "${pr}" --repo "${GITHUB_REPOSITORY}" >/dev/null 2>&1 || true ;;
    DIRTY)
      echo "::error::PR #${pr} 与 main 冲突"
      exit 1
      ;;
  esac
  sleep 15
done

if [ "${state}" != "CLEAN" ]; then
  echo "::error::PR #${pr} 在等待窗口内未变为可合并状态（最后状态：${state}）"
  exit 1
fi