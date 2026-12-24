#!/usr/bin/env bash
# Wait until a pull request's required checks pass.
#
# GitHub reports CLEAN when every check passed, and UNSTABLE when all required
# checks passed while non-required checks are still pending (for example the
# full OpenWrt qualification matrix on a README-only pull request). Both mean
# the pull request can be merged, so wait for either and fail fast as soon as
# any check reports a failure. An already-merged pull request is a success.
set -euo pipefail

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  echo "usage: $0 <pr-number> [attempts]" >&2
  exit 2
fi

pr="$1"
attempts="${2:-80}"
merge_state=""

for _ in $(seq 1 "${attempts}"); do
  view="$(gh pr view "${pr}" --repo "${GITHUB_REPOSITORY}" --json state,mergeStateStatus --jq '[.state,.mergeStateStatus] | @tsv')"
  pr_state="${view%%$'\t'*}"
  merge_state="${view#*$'\t'}"
  if [ "${pr_state}" = "MERGED" ]; then
    echo "PR #${pr} 已合并"
    exit 0
  fi
  if [ "${pr_state}" = "CLOSED" ]; then
    echo "::error::PR #${pr} 已关闭但未合并"
    exit 1
  fi
  checks="$(gh pr checks "${pr}" --repo "${GITHUB_REPOSITORY}" --json name,bucket 2>/dev/null || true)"
  if [ -z "${checks}" ]; then
    checks="[]"
  fi
  failed="$(jq -r 'if type == "array" then .[] | select(.bucket == "fail") | .name else empty end' <<<"${checks}")"
  if [ -n "${failed}" ]; then
    echo "::error::PR #${pr} 检查失败：$(printf '%s\n' "${failed}" | paste -sd ',' -)"
    exit 1
  fi
  case "${merge_state}" in
    CLEAN|UNSTABLE) break ;;
    BEHIND) gh pr update-branch "${pr}" --repo "${GITHUB_REPOSITORY}" >/dev/null 2>&1 || true ;;
    DIRTY)
      echo "::error::PR #${pr} 与 main 冲突"
      exit 1
      ;;
  esac
  sleep 15
done

case "${merge_state}" in
  CLEAN|UNSTABLE) ;;
  *)
    echo "::error::PR #${pr} 在等待窗口内未变为可合并状态（最后状态：${merge_state}）"
    exit 1
    ;;
esac