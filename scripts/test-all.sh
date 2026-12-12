#!/usr/bin/env bash
# Canonical full-suite invocation for housing-decision-engine.
#
# WHY THIS EXISTS: the root pyproject's `testpaths = ["tests"]` EXCLUDES demoflow/tests/,
# and `demoflow/` is a SEPARATE uv project with its own env — so NEITHER `pytest` alone
# covers both suites. A repo-root `uv run python -m pytest` runs only the hde suite; a
# `cd demoflow && uv run pytest` runs only the demoflow suite. This runs BOTH and exits
# non-zero if EITHER fails. It is the canonical "did I break anything" check (see AGENTS.md).
#
# HOW IT RUNS: by default each suite runs across 8 pytest-xdist workers (`-n 8`, not `auto`:
# the cores are shared), at `nice -n 10`, under `timeout`, and inside a 32 GB memory scope
# where `systemd-run --user` works. Tests marked `serial` assert on wall time, which other
# workers' load would move, so the hde suite runs them afterwards in one process: its total
# is the two pytest lines added. `--serial` runs each suite in one process, as before.
#
# HOW TO WAIT ON IT: the first line names a result file (set TEST_ALL_RESULT to choose it);
# the last line, on every exit, is `RESULT exit=N`, and the same line lands in that file
# only when the run has ended. Watch the file; do not grep the log.
#   TEST_ALL_TIMEOUT  seconds per pytest run (default 2400 parallel, 5400 serial)
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

result_file="${TEST_ALL_RESULT:-${TMPDIR:-/tmp}/hde-test-all.$$.result}"
rm -f "$result_file"
echo "== result file: $result_file"
child=
finish() {
  local rc=$?
  echo "RESULT exit=$rc"
  printf 'RESULT exit=%s\n' "$rc" > "$result_file.tmp" && mv -f "$result_file.tmp" "$result_file"
}
# A signal stops the pytest run in flight (timeout passes it to the run's whole process
# group), then exits through finish.
stop() {
  if [ -n "$child" ]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" 2>/dev/null || true; fi
  exit "$1"
}
trap finish EXIT
trap 'stop 129' HUP
trap 'stop 130' INT
trap 'stop 143' TERM

# Parsed after the traps, so a bad flag ends with its own RESULT line too.
mode=parallel
case "${1:-}" in
  "") ;;
  --serial) mode=serial ;;
  *) echo "usage: $0 [--serial]" >&2; exit 2 ;;
esac

if [ "$mode" = parallel ]; then
  limit="${TEST_ALL_TIMEOUT:-2400}"
  xdist=(--with pytest-xdist)
  workers=(-n 8)
else
  limit="${TEST_ALL_TIMEOUT:-5400}"
  xdist=()
  workers=()
fi
bound=()
if command -v timeout >/dev/null 2>&1; then
  bound=(timeout -k 30 "$limit")
else
  echo "== note: no timeout command here; the runs are not time-limited"
fi
if command -v systemd-run >/dev/null 2>&1 \
   && systemd-run --user --scope -q -p MemoryMax=32G -p MemorySwapMax=0 true >/dev/null 2>&1; then
  bound+=(systemd-run --user --scope -q -p MemoryMax=32G -p MemorySwapMax=0)
fi
# One pytest run in directory $1: bounded in time and memory, at low priority, in the
# background so a signal to this script reaches it at once. Past its limit it exits 124.
bounded() {
  local dir=$1 rc=0
  shift
  ( cd "$dir" && exec ${bound[@]+"${bound[@]}"} nice -n 10 "$@" ) &
  child=$!
  wait "$child" || rc=$?
  child=
  if [ "$rc" -eq 124 ]; then echo "== stopped: passed the ${limit} s limit" >&2; fi
  return "$rc"
}

# ---------------------------------------------------------------------------
# Running from a git WORKTREE
# ---------------------------------------------------------------------------
# demoflow depends on a sibling package by RELATIVE path (`../../actuarial-system`,
# a ruling — see demoflow/pyproject.toml). From a worktree that resolves
# to <repo>/.claude/worktrees/actuarial-system, which does not exist, and `uv`
# refuses before running a single test.
#
# This gate must never report success on one suite while silently skipping the
# other, so it resolves the sibling or REFUSES. The link it creates lives inside
# this repo's own gitignored worktree directory, is idempotent, and is announced.
# The sibling sits beside the MAIN checkout, which is not `$root/..` from a
# worktree. `git rev-parse --git-common-dir` points at the main checkout's .git
# whatever tree we are standing in, so its grandparent is the directory the
# sibling shares with this repo.
main_git="$(cd "$root" && git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
if [ -n "$main_git" ]; then
  sibling="$(cd "$(dirname "$main_git")/.." && pwd)/actuarial-system"
else
  sibling="$(cd "$root/.." && pwd)/actuarial-system"
fi
expected="$(cd "$root/demoflow" 2>/dev/null && pwd)/../../actuarial-system"
if [ ! -e "$expected" ]; then
  if [ -d "$sibling" ]; then
    link_dir="$(dirname "$expected")"
    mkdir -p "$link_dir"
    ln -sfn "$sibling" "$expected"
    echo "== note: linked $expected -> $sibling"
    echo "   (running from a worktree; demoflow's relative path dependency needs it)"
  else
    echo "REFUSING: demoflow's path dependency does not resolve." >&2
    echo "  expected: $expected" >&2
    echo "  and no sibling package at: $sibling" >&2
    echo "  Running only the hde suite here would report a green gate for half the" >&2
    echo "  tests, so this exits instead. Run from the main checkout, or place the" >&2
    echo "  actuarial-system package beside this repo." >&2
    exit 2
  fi
fi

# Both suites always run, so one long run reports every red; the exit is the first failure's.
rc=0
keep() { [ "$rc" -ne 0 ] || rc=$1; }
echo "== hde suite (repo root, $mode) =="
if [ "$mode" = parallel ]; then
  bounded "$root" uv run --extra dev "${xdist[@]}" python -m pytest -q "${workers[@]}" -m "not serial" || keep $?
  echo "== hde suite: tests marked serial, one process =="
  bounded "$root" uv run --extra dev python -m pytest -q -m serial || keep $?
else
  bounded "$root" uv run --extra dev python -m pytest -q || keep $?
fi

echo "== demoflow suite ($mode) =="
bounded "$root/demoflow" uv run --extra dev ${xdist[@]+"${xdist[@]}"} pytest -q ${workers[@]+"${workers[@]}"} || keep $?

if [ "$rc" -eq 0 ]; then echo "== both suites passed =="; fi
exit "$rc"
