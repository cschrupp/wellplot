#!/usr/bin/env bash
set -euo pipefail

readonly REPO_ROOT="/home/user/projects/well_log_os"
readonly WATCHDOG_SECONDS=10800
readonly TERMINATION_GRACE_SECONDS=10

usage() {
    printf 'Usage: %s {preflight|execute|planner-smoke} {d4|final|a10-53|h1-development|h1b-development|s03-revised-development|isolated-specialists|response-agent-development|reasoning-mode-development|qwen4-schema} AUTHORIZATION_JSON\n       %s notebook-smoke {cbl|s06-pq} AUTHORIZATION_JSON\n       %s notebook-smoke integrated [AUTHORIZATION_JSON]\n' "$0" "$0" "$0" >&2
}

routine_integrated_smoke=false
if [[ $# -eq 2 && "$1" == "notebook-smoke" && "$2" == "integrated" ]]; then
    routine_integrated_smoke=true
elif [[ $# -ne 3 ]]; then
    usage
    exit 64
fi

mode="$1"
population="$2"
authorization_path=""
if [[ "$routine_integrated_smoke" != true ]]; then
    authorization_path="$3"
fi

case "$mode" in
    preflight)
        runner_mode="--provider-free-preflight"
        ;;
    execute)
        runner_mode="--execute-live"
        ;;
    planner-smoke)
        runner_mode="--execute-planner-smoke"
        ;;
    notebook-smoke)
        if [[ "$population" != "cbl" && "$population" != "s06-pq" && "$population" != "integrated" ]]; then
            usage
            exit 64
        fi
        runner_mode="--execute-notebook-smoke"
        ;;
    *)
        usage
        exit 64
        ;;
esac

if [[ "$mode" != "notebook-smoke" ]]; then
    case "$population" in
        d4|final|a10-53|h1-development|h1b-development|s03-revised-development|isolated-specialists|response-agent-development|reasoning-mode-development|qwen4-schema) ;;
        *)
            usage
            exit 64
            ;;
    esac
fi

if [[ "$population" == "qwen4-schema" && "$mode" != "preflight" && "$mode" != "planner-smoke" ]]; then
    usage
    exit 64
fi

if [[ "$routine_integrated_smoke" != true ]]; then
    if [[ "$authorization_path" != /* ]]; then
        authorization_path="$REPO_ROOT/$authorization_path"
    fi
    if [[ ! -f "$authorization_path" ]]; then
        printf 'Authorization descriptor not found: %s\n' "$authorization_path" >&2
        exit 66
    fi
fi

cd -- "$REPO_ROOT"
if [[ "$(pwd -P)" != "$REPO_ROOT" ]] ||
    [[ "$(git rev-parse --show-toplevel)" != "$REPO_ROOT" ]]; then
    printf 'Canonical repository root mismatch.\n' >&2
    exit 78
fi

umask 077
runner_args=("$runner_mode")
if [[ "$mode" != "notebook-smoke" ]]; then
    runner_args+=(--population "$population")
elif [[ "$population" == "integrated" ]]; then
    runner_args+=(--integrated-notebook-profile)
fi
if [[ "$routine_integrated_smoke" == true ]]; then
    runner_args+=(--routine-integrated-smoke)
else
    runner_args+=(--authorization-json "$authorization_path")
fi
exec timeout \
    --signal=TERM \
    --kill-after="${TERMINATION_GRACE_SECONDS}s" \
    "${WATCHDOG_SECONDS}s" \
    env PYTHONPATH="$REPO_ROOT:$REPO_ROOT/src:$REPO_ROOT/scripts" \
    "$REPO_ROOT/.venv/bin/python" \
    -m scripts.nlp_d5_live_semantic_qualification \
    "${runner_args[@]}"
