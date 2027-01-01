#!/usr/bin/env bash

# quirk: shellcheck applies a directive to the whole file only when it stands above the first command
# shellcheck disable=SC2329
set -uo pipefail

# quirk: cd with an empty string does nothing and returns zero
cd "$(git rev-parse --show-toplevel)" || exit 1

export CI="${CI:-true}"

if command -v uv >/dev/null 2>&1; then
  UV="uv"
elif [ -x .venv/bin/uv ]; then
  UV="$PWD/.venv/bin/uv"
elif [ -x .venv/Scripts/uv.exe ]; then
  UV="$PWD/.venv/Scripts/uv.exe"
else
  echo "uv not found on PATH, at .venv/bin/uv or at .venv/Scripts/uv.exe. Run: uv sync --extra dev" >&2
  exit 2
fi
export UV

SIFT_CI_CHECKOUTS="${SIFT_CI_CHECKOUTS:-1}"

# shellcheck source=scripts/coverage_gates.sh
. scripts/coverage_gates.sh
sift_ci_take_env
CI_JOBS="$(sift_ci_jobs)"
sift_ci_load_warning

# quirk: Git for Windows rewrites any argument that looks like a POSIX path before the program sees it
if command -v cygpath >/dev/null 2>&1; then
  export MSYS_NO_PATHCONV=1
fi

if [ -t 1 ]; then
  BOLD=$'\033[1m'; RED=$'\033[31m'; GREEN=$'\033[32m'; DIM=$'\033[2m'; RESET=$'\033[0m'
else
  BOLD=""; RED=""; GREEN=""; DIM=""; RESET=""
fi

FAILURES=()
PASSES=0
SKIPS=()

step() {  # step "label" command...
  local label="$1"; shift
  printf '\n%b>> %s%b\n' "$BOLD" "$label" "$RESET"
  local start=$SECONDS
  if "$@"; then
    PASSES=$((PASSES + 1))
    printf '%bPASS%b  %s  %b(%ds)%b\n' "$GREEN" "$RESET" "$label" "$DIM" "$((SECONDS - start))" "$RESET"
  else
    local rc=$?
    FAILURES+=("$label")
    printf '%bFAIL%b  %s  %b(exit %d, %ds)%b\n' "$RED" "$RESET" "$label" "$DIM" "$rc" "$((SECONDS - start))" "$RESET"
  fi
}

skip() {  # skip "label" "reason"
  SKIPS+=("$1 ($2)")
  printf '\n%bSKIP%b  %s  %b(%s)%b\n' "$DIM" "$RESET" "$1" "$DIM" "$2" "$RESET"
}

WEB_DEPS_READY=0
DESKTOP_DEPS_READY=0

ensure_web_deps() {
  [ "$WEB_DEPS_READY" = "1" ] && return 0
  # quirk: npm records the lock file it installed from at node_modules/.package-lock.json
  marker=frontend/node_modules/.package-lock.json
  if [ ! -d frontend/node_modules ] || [ ! -f "$marker" ] || [ frontend/package-lock.json -nt "$marker" ]; then
    ( cd frontend && npm ci --no-audit --no-fund ) || return 1
  else
    printf '%breusing frontend/node_modules (delete it to force a clean install)%b\n' "$DIM" "$RESET"
  fi
  icon_map=frontend/src/lib/generated/icon-codepoints.json
  if [ ! -f "$icon_map" ] || [ ! -d frontend/static/fonts ] \
     || [ frontend/src/lib/design/icons.ts -nt "$icon_map" ] \
     || [ frontend/scripts/prepare_fonts.js -nt "$icon_map" ]; then
    ( cd frontend && npm run fonts ) || return 1
  fi
  WEB_DEPS_READY=1
}

WEB_BUILT=0
ensure_web_build() {
  [ "$WEB_BUILT" = "1" ] && return 0
  ensure_web_deps || return 1
  ( cd frontend && npm run build:ifstale ) || return 1
  WEB_BUILT=1
}

_secrets() { scripts/gitleaks_full_history.sh; }
job_secrets() {
  if command -v gitleaks >/dev/null 2>&1; then
    step "secrets: full-history scan" _secrets
  else
    skip "secrets: full-history scan" "gitleaks not installed"
  fi
}

_actionlint() { actionlint; }
job_hygiene() {
  step "hygiene: repo layout and ascii" bash scripts/check_repo_hygiene.sh
  step "hygiene: no double-hyphen dash, em dashes in copy" "$UV" run python scripts/check_display_dashes.py
  step "hygiene: code length may only fall" "$UV" run python scripts/check_code_shape.py
  step "hygiene: the code carries no comments" "$UV" run python scripts/check_comments.py
  if command -v actionlint >/dev/null 2>&1; then
    step "hygiene: the workflow says what it means" _actionlint
  else
    skip "hygiene: the workflow says what it means" "actionlint not installed"
  fi
}

_ruff_check()   { "$UV" run ruff check .; }
_ruff_format()  { "$UV" run ruff format --check .; }
_mypy()         { "$UV" run mypy --platform win32; }
_semgrep_test() { "$UV" run python scripts/venv_tool.py semgrep --test --config semgrep/ semgrep/; }
_semgrep_scan() { "$UV" run python scripts/venv_tool.py semgrep scan --config semgrep/ --error; }
# quirk: bash does not scope a RETURN trap to the function that sets it, so it fires again as the caller returns
# quirk: pip-audit cannot read /dev/stdin on Windows
_pip_audit() {
  local exported native status=0
  exported="$(mktemp -t sift-requirements.XXXXXX)"
  native="$exported"
  if command -v cygpath >/dev/null 2>&1; then native="$(cygpath -w "$exported")"; fi
  if ! "$UV" export --frozen --no-emit-project --extra dev --format requirements-txt > "$exported"
  then
    rm -f "$exported"
    return 1
  fi
  # shellcheck disable=SC2046  # one word an id
  "$UV" run pip-audit --strict $(sed -n 's/^\([A-Z][A-Z0-9-]*\)\t.*/--ignore-vuln \1/p' scripts/python_advisories_accounted.tsv) \
    -r "$native" || status=$?
  rm -f "$exported"
  return "$status"
}
job_python_static() {
  step "lint: ruff check"            _ruff_check
  step "format: ruff format --check" _ruff_format
  step "types: mypy"                 _mypy
  step "semgrep: rules self-test"    _semgrep_test
  step "semgrep: scan"               _semgrep_scan
  step "audit: pip-audit"            _pip_audit
}

_pytest_all() { "$UV" run pytest -n "$CI_JOBS"; }

_pytest_parser_properties() {
  "$UV" run pytest src/sift/slices/search/tests/test_properties.py -p no:randomly --hypothesis-seed=0
}

run_coverage_gates() {
  local idx
  printf '\n%b>> coverage gates: %d gates, %s at a time, %s processes each%b\n' \
    "$BOLD" "${#COV_FNS[@]}" "$(cov_at_once)" "$COV_INNER" "$RESET"
  run_cov_gates
  for (( idx = 0; idx < ${#COV_LABELS[@]}; idx++ )); do
    printf '\n%b>> %s%b\n' "$BOLD" "${COV_LABELS[$idx]}" "$RESET"
    cat "$COV_DIR/$idx.out"
    if [ "${COV_RCS[$idx]}" = "0" ]; then
      PASSES=$((PASSES + 1))
      printf '%bPASS%b  %s  %b(%ds)%b\n' \
        "$GREEN" "$RESET" "${COV_LABELS[$idx]}" "$DIM" "${COV_SECS[$idx]}" "$RESET"
    else
      FAILURES+=("${COV_LABELS[$idx]}")
      printf '%bFAIL%b  %s  %b(exit %d, %ds)%b\n' \
        "$RED" "$RESET" "${COV_LABELS[$idx]}" "$DIM" "${COV_RCS[$idx]}" "${COV_SECS[$idx]}" "$RESET"
    fi
  done
  cov_gates_cleanup
}
_pytest_gates() { "$UV" run pytest tests/gates -m unit -n "$CI_JOBS" --ignore=tests/gates/test_authz_matrix.py; }
job_gates() {
  step "gates: the repository's own rules, the unit tier" _pytest_gates
}

job_test() {
  if ! ensure_web_build; then
    FAILURES+=("test: client build (prerequisite): PYTEST + ALL COVERAGE GATES SKIPPED, NOT PASSED")
    printf '%b!! client build failed: the ENTIRE Python suite and every coverage gate were SKIPPED.\n   The passed count below does NOT include the backend. This is a failure, not a pass.%b\n' "$RED" "$RESET"
    return
  fi
  step "test: full suite (pytest -n $CI_JOBS)" _pytest_all
  step "properties: the query parser against arbitrary input" _pytest_parser_properties
  run_coverage_gates
}

_web_case()     { ( cd frontend && npm run gate:case ); }
_web_licenses() { ( cd frontend && npm run gate:licenses ); }
_web_check()    { ( cd frontend && npm run check ); }
_web_format()   { ( cd frontend && npm run format:check ); }
_web_unit()     { ( cd frontend && npm run test:unit:coverage ); }
_web_clientcov(){ ( cd frontend && node scripts/check_client_coverage.js ); }
_web_build()    { ensure_web_build; }
_web_offline()  { ( cd frontend && npm run gate:offline ); }
_web_tokens()   { ( cd frontend && npm run gate:tokens ); }
_web_tokdefs()  { ( cd frontend && npm run gate:tokens-exist ); }
_web_theme()    { ( cd frontend && npm run gate:theme ); }
_web_chrome()   { ( cd frontend && npm run gate:chrome ); }
_web_comments() { ( cd frontend && npm run gate:comments ); }
_web_deadcss()  { ( cd frontend && npm run gate:dead-css ); }
_web_bitsfirst(){ ( cd frontend && npm run gate:bits-first ); }
_web_designentries(){ ( cd frontend && npm run gate:design-entries ); }
_web_designfence(){ ( cd frontend && npm run gate:design-fence ); }
_web_dependencies(){ ( cd frontend && npm run gate:dependencies ); }
_web_handroll() { ( cd frontend && npm run gate:handrolled ); }
_web_hover()    { ( cd frontend && npm run gate:hover ); }
_web_onefield() { ( cd frontend && npm run gate:one-field ); }
_web_shortcuts() { ( cd frontend && npm run gate:shortcuts ); }
_web_scrollbar(){ ( cd frontend && npm run gate:one-scrollbar ); }
_web_capped()   { ( cd frontend && npm run gate:capped-scroller ); }
_web_styled()   { ( cd frontend && npm run gate:styled ); }
_web_handed()   { ( cd frontend && npm run gate:handed-class ); }
_web_csscomments(){ ( cd frontend && npm run gate:css-comments ); }
_web_anchored() { ( cd frontend && npm run gate:anchored-globals ); }
_web_windowchrome(){ ( cd frontend && npm run gate:window-chrome ); }
_web_effectloop(){ ( cd frontend && npm run gate:effect-load-loop ); }
_web_onefacts() { ( cd frontend && npm run gate:one-facts ); }
_web_onestep()  { ( cd frontend && npm run gate:one-step ); }
_web_oneservertype(){ ( cd frontend && npm run gate:one-server-type ); }
_web_settingsfollowed(){ ( cd frontend && npm run gate:settings-followed ); }
_web_tooltipname(){ ( cd frontend && npm run gate:tooltip-name ); }
_web_settingsrow(){ ( cd frontend && npm run gate:settings-row ); }
_web_onetimeformat(){ ( cd frontend && npm run gate:one-time-format ); }
_web_vocabulary(){ ( cd frontend && npm run gate:vocabulary ); }
_web_codeshape(){ ( cd frontend && npm run gate:code-shape ); }
_web_audit()    { ( cd frontend && npm audit --audit-level=high ); }
job_web() {
  ensure_web_deps || { FAILURES+=("web: npm ci (prerequisite)"); return; }
  step "web: no two paths differ by capitals" _web_case
  step "web: licence compatibility"    _web_licenses
  step "web: svelte-check (types)"     _web_check
  step "web: prettier --check"         _web_format
  step "web: vitest unit"              _web_unit
  step "web: what the client tests reach" _web_clientcov
  step "web: production build"         _web_build
  step "web: nothing fetched off-box"  _web_offline
  step "web: colour only in tokens"    _web_tokens
  step "web: every token resolves"     _web_tokdefs
  step "web: one theme only"           _web_theme
  step "web: no native browser chrome" _web_chrome
  step "web: the code carries no comments" _web_comments
  step "web: bits-ui first, or why not" _web_bitsfirst
  step "web: every primitive declares itself" _web_designentries
  step "web: the fence around the design system" _web_designfence
  step "web: every dependency says why" _web_dependencies
  step "web: one scrollbar"            _web_scrollbar
  step "web: capped scrollers"         _web_capped
  step "web: every class is styled"    _web_styled
  step "web: a handed class is reachable" _web_handed
  step "web: every css comment closes" _web_csscomments
  step "web: every global rule is bounded" _web_anchored
  step "web: the title strip is cleared with padding" _web_windowchrome
  step "web: no effect loops on its own load" _web_effectloop
  step "web: one definition of a file's facts" _web_onefacts
  step "web: one step through a clip" _web_onestep
  step "web: every setting read is followed" _web_settingsfollowed
step "web: a tooltip is the name it announces" _web_tooltipname
step "web: a settings pane is a column of rows" _web_settingsrow
step "web: one time format, written once" _web_onetimeformat
step "web: the words on screen are the agreed ones" _web_vocabulary
  step "web: code length may only fall" _web_codeshape
  step "web: the server's shapes described once" _web_oneservertype
  step "web: hand-rolled copies"       _web_handroll
  step "web: hover answers"           _web_hover
  step "web: one field"               _web_onefield
  step "web: undeclared shortcuts"    _web_shortcuts
  step "web: no style rule matches nothing" _web_deadcss
  step "web: npm audit (high)"         _web_audit
}

ensure_desktop_deps() {
  [ "$DESKTOP_DEPS_READY" = "1" ] && return 0
  marker=desktop/node_modules/.package-lock.json
  if [ ! -d desktop/node_modules ] || [ ! -f "$marker" ] || [ desktop/package-lock.json -nt "$marker" ]; then
    ( cd desktop && npm ci --no-audit --no-fund ) || return 1
  else
    printf '%breusing desktop/node_modules (delete it to force a clean install)%b\n' "$DIM" "$RESET"
  fi
  DESKTOP_DEPS_READY=1
}
_desktop_types()    { ( cd desktop && npm run typecheck ); }
_desktop_coverage() { ( cd desktop && npm run gate:coverage ); }
_desktop_audit()    { ( cd desktop && npm run gate:audit ); }
job_desktop() {
  ensure_desktop_deps || { FAILURES+=("desktop: npm ci (prerequisite)"); return; }
  step "desktop: typecheck"                    _desktop_types
  step "desktop: what the shell's tests reach" _desktop_coverage
  step "desktop: npm audit (high)"             _desktop_audit
}

E2E_CAP=4
_e2e() {
  local workers="$CI_JOBS"
  [ "$workers" -gt "$E2E_CAP" ] && workers="$E2E_CAP"
  local shard a_shard_failed=0
  for shard in $(node -e "console.log(Object.keys(require('./frontend/e2e/shards.json')).join(' '))"); do
    ( cd frontend && E2E_SHARD="$shard" E2E_WORKERS="$workers" npm run test:e2e ) || a_shard_failed=1
  done
  return "$a_shard_failed"
}
_playwright_browsers() { ( cd frontend && npx playwright install chromium ); }
job_e2e() {
  ensure_web_deps || { FAILURES+=("e2e: npm ci (prerequisite)"); return; }
  step "e2e: install chromium (idempotent)" _playwright_browsers
  step "e2e: playwright"                     _e2e
}

_schema_regen() {
  "$UV" run python scripts/dump_openapi.py frontend/openapi.json || return 1
  ( cd frontend && npx openapi-typescript openapi.json -o src/lib/api/schema.d.ts )
}
_schema_diff() {
  git diff --exit-code -- frontend/openapi.json frontend/src/lib/api/schema.d.ts
}
job_schema() {
  ensure_web_deps || { FAILURES+=("schema: npm ci (prerequisite)"); return; }
  step "schema: regenerate client types" _schema_regen
  step "schema: types match the server"  _schema_diff
}

_wheels() { "$UV" run python scripts/check_windows_wheels.py --extra dev; }
job_wheels() {
  step "wheels: every dependency has a Windows wheel" _wheels
}

_sbom_gen()      { "$UV" run bash scripts/sbom.sh sbom.cdx.json; }
_sbom_licenses() { "$UV" run python scripts/check_licenses.py sbom.cdx.json; }
job_sbom() {
  step "sbom: generate from lockfile" _sbom_gen
  step "sbom: licence compatibility"  _sbom_licenses
}

SHIPPED_CORPUS=src/sift/kernel/tests/fixtures/ingress
_shipped_present() {
  [ -x vendor/bin/ffmpeg.exe ] || {
    echo "no vendor/bin/ffmpeg.exe: fetch the shipped tools with: uv run python scripts/fetch_vendor.py"
    return 1
  }
}
_shipped_ingress()       { "$UV" run python scripts/check_ingress_corpus.py "$SHIPPED_CORPUS"; }
_shipped_faces()         { "$UV" run python scripts/check_face_runtime.py; }
_shipped_stills()        { "$UV" run python scripts/check_derivatives.py "$SHIPPED_CORPUS"; }
_shipped_animated_webp() { "$UV" run python scripts/check_animated_webp.py "$SHIPPED_CORPUS"; }
_shipped_remux()         { "$UV" run python scripts/check_remux.py; }
_shipped_compress()      { "$UV" run python scripts/check_compress.py; }
_shipped_selftest()      { "$UV" run python scripts/check_selftest.py; }
job_shipped() {
  step "shipped: the vendored tools are here"         _shipped_present
  step "shipped: ingress gate on the shipped ffmpeg"  _shipped_ingress
  step "shipped: face runtime, and no model in it"    _shipped_faces
  step "shipped: a still from the shipped ffmpeg"     _shipped_stills
  step "shipped: animated WebP is readable"           _shipped_animated_webp
  step "shipped: the repair on the shipped ffmpeg"    _shipped_remux
  step "shipped: compressing on the shipped ffmpeg"   _shipped_compress
  step "shipped: measuring this machine on the shipped ffmpeg" _shipped_selftest
}

run_quick() {
  job_secrets
  job_hygiene
  job_python_static
  job_sbom
  job_wheels
  job_web
  job_schema
  job_gates
  job_desktop
}

run_default() {
  job_secrets
  job_hygiene
  job_python_static
  job_web
  job_desktop
  job_schema
  job_test
  job_e2e
  job_wheels
  job_sbom
  job_shipped
}

TARGET="${1:-quick}"
printf '%bci-local: %s%b\n' "$BOLD" "$TARGET" "$RESET"
case "$TARGET" in
  quick|"")      run_quick ;;
  --all|all)     run_default ;;
  py|python)     job_python_static; job_test ;;
  web|client)    job_web ;;
  desktop|shell) job_desktop ;;
  test|tests)    job_test ;;
  gates)         job_gates ;;
  e2e)           job_e2e ;;
  secrets)       job_secrets ;;
  hygiene)       job_hygiene ;;
  schema)        job_schema ;;
  wheels)        job_wheels ;;
  sbom)          job_sbom ;;
  shipped)       job_shipped ;;
  -h|--help)
    cat <<'HELP'
Runs the checks GitHub runs, on this computer, reusing what is installed and built here.
Every one runs, and those that failed are listed at the end. The exit code is how many failed.

  scripts/ci-local.sh                 what quick.yml runs on every pull request (the default)
  scripts/ci-local.sh --all           every check: the whole suite, coverage, e2e and the shipped tools
  scripts/ci-local.sh py              only the Python checks (lint, format, types, semgrep, audit, tests, coverage)
  scripts/ci-local.sh web             only the browser client's (types, format, unit, build, offline and token gates, audit)
  scripts/ci-local.sh test            only the test suite and the per-module coverage gates
  scripts/ci-local.sh gates           only the repository's gate tests quick.yml runs (the unit tier)
  scripts/ci-local.sh e2e             only the end-to-end browser run
  scripts/ci-local.sh secrets         only the full-history secret scan
  scripts/ci-local.sh schema          only the client-types-match-server check
  scripts/ci-local.sh wheels          only the Windows-wheel check for the pinned interpreter
  scripts/ci-local.sh sbom            only the bill-of-materials and licence check
  scripts/ci-local.sh shipped         only the shipped tools (vendor/bin and the face runtime), run for real

  SIFT_CI_CHECKOUTS=3      how many checkouts share this computer's cores
  FORCE_WEB_BUILD=1        build the client even if the built one looks current
HELP
    exit 0
    ;;
  *)
    echo "unknown target: $1 (try --help)" >&2
    exit 2
    ;;
esac

printf '\n%b=====================================%b\n' "$BOLD" "$RESET"
printf '%bpassed: %d   failed: %d   skipped: %d%b\n' "$BOLD" "$PASSES" "${#FAILURES[@]}" "${#SKIPS[@]}" "$RESET"
if [ "${#SKIPS[@]}" -gt 0 ]; then
  printf '%bskipped:%b\n' "$DIM" "$RESET"
  for s in "${SKIPS[@]}"; do printf '  %s\n' "$s"; done
fi
if [ "${#FAILURES[@]}" -gt 0 ]; then
  printf '%bfailed gates:%b\n' "$RED" "$RESET"
  for f in "${FAILURES[@]}"; do printf '  %s%s%s\n' "$RED" "$f" "$RESET"; done
  exit "${#FAILURES[@]}"
fi
printf '%ball gates passed%b\n' "$GREEN" "$RESET"
exit 0
