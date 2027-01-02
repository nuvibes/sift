#!/usr/bin/env bash

sift_ci_take_env() {
  CI_JOBS_RESOLVED="$(sift_ci_jobs)"
  unset SIFT_CI_JOBS SIFT_CI_RESERVE SIFT_CI_CHECKOUTS
}

_sift_ci_checkouts() {
  local n
  n="$(git worktree list 2>/dev/null | wc -l)" || n=1
  [ -z "$n" ] || [ "$n" -lt 1 ] && n=1
  printf '%s\n' "$n"
}

sift_ci_jobs() {
  if [ -n "${CI_JOBS_RESOLVED:-}" ]; then
    printf '%s\n' "$CI_JOBS_RESOLVED"
    return 0
  fi
  if [ -n "${SIFT_CI_JOBS:-}" ]; then
    printf '%s\n' "$SIFT_CI_JOBS"
    return 0
  fi
  local cores reserve checkouts n
  cores="$(nproc 2>/dev/null || echo 2)"
  reserve="${SIFT_CI_RESERVE:-$(( cores / 4 ))}"
  [ "$reserve" -lt 2 ] && reserve=2
  checkouts="${SIFT_CI_CHECKOUTS:-$(_sift_ci_checkouts)}"
  [ "$checkouts" -lt 1 ] && checkouts=1
  n=$(( (cores - reserve) / checkouts ))
  [ "$n" -lt 2 ] && n=2
  printf '%s\n' "$n"
}

sift_ci_load_warning() {
  local cores load
  cores="$(nproc 2>/dev/null || echo 2)"
  load="$(cut -d' ' -f1 /proc/loadavg 2>/dev/null | cut -d. -f1)" || return 0
  [ -z "$load" ] && return 0
  if [ "$load" -ge "$cores" ]; then
    printf '\n!! load is %s on %s cores before this run has started.\n' "$load" "$cores" >&2
    printf '!! Something else is already using this machine. A failure from this run may be\n' >&2
    printf '!! load-induced rather than real. Re-run it on a quiet box before believing it.\n\n' >&2
  fi
}

COV_INNER="${COV_INNER:-4}"

COV_PART_GATES=("access 5" "people 2" "faces 2")

cov_parts_of() {  # cov_parts_of <name>: how many parts the gate runs in
  local one
  for one in "${COV_PART_GATES[@]}"; do
    if [ "${one% *}" = "$1" ]; then printf '%s\n' "${one#* }"; return 0; fi
  done
  return 1
}

cov_part() {  # cov_part <name> <k> <n> <test-path>... <--cov=...>...
  local name="$1" k="$2" n="$3" one tests=() rest=() mine=()
  shift 3
  for one in "$@"; do
    case "$one" in --*) rest+=("$one") ;; *) tests+=("$one") ;; esac
  done
  _find_uv || return 2
  mapfile -t mine < <("$UV" run python .github/scripts/shard_tests.py --deal "$(( k - 1 ))" "$n" "${tests[@]}")
  if [ "${#mine[@]}" -eq 0 ]; then
    echo "part $k of $n of the $name gate has no test file to run" >&2
    return 2
  fi
  if [ -z "${COVERAGE_FILE:-}" ] || [ -z "${COV_PARTS:-}" ]; then
    echo "a part of the $name gate measures nothing on its own: run it through run_cov_gates" >&2
    return 2
  fi
  cov_measured 0 "${mine[@]}" "${rest[@]}" || return
  mkdir -p "$COV_PARTS" && cp "$COVERAGE_FILE" "$COV_PARTS/$name.$k-of-$n"
}

cov_whole() {  # cov_whole <name> <dir>: the gate's parts under <dir>, combined and held to 100%
  local name="$1" dir="$2" n k found parts=()
  n="$(cov_parts_of "$name")" || return 2
  _find_uv || return 2
  for (( k = 1; k <= n; k++ )); do
    found="$(find "$dir" -type f -name "$name.$k-of-$n" | head -1)"
    if [ -z "$found" ]; then
      echo "part $k of $n of the $name gate left no measurements under $dir" >&2
      return 1
    fi
    parts+=("$found")
  done
  local whole="$dir/$name.whole"
  COVERAGE_FILE="$whole" "$UV" run coverage combine --keep "${parts[@]}" || return
  COVERAGE_FILE="$whole" "$UV" run coverage report --show-missing --fail-under=100
}

_find_uv() {
  if [ -z "${UV:-}" ]; then
    if command -v uv >/dev/null 2>&1; then
      UV="uv"
    elif [ -x .venv/bin/uv ]; then
      UV="$PWD/.venv/bin/uv"
    elif [ -x .venv/Scripts/uv.exe ]; then
      UV="$PWD/.venv/Scripts/uv.exe"
    else
      echo "uv not found on PATH, at .venv/bin/uv or at .venv/Scripts/uv.exe. Run: uv sync --extra dev" >&2
      return 2
    fi
  fi
  export UV
}

cov_handed() {
  (
    # shellcheck disable=SC2329  # called by the gate functions run below
    cov_part() { shift 3; cov_measured 0 "$@"; }
    # shellcheck disable=SC2329  # called by the gate functions run below
    cov_measured() {
      local one
      shift
      for one in "$@"; do printf '%s\t%s\n' "${COV_LABELS[$at]}" "$one"; done
    }
    local at
    for (( at = 0; at < ${#COV_FNS[@]}; at++ )); do "${COV_FNS[$at]}" || exit; done
  )
}

cov_test_paths() {
  cov_handed | cut -f2 | sed '/^--/d' | sort -u
  return "${PIPESTATUS[0]}"
}

cov_dealt() {  # cov_dealt N
  local k
  if ! [[ "${1:-}" =~ ^[1-9][0-9]*$ ]]; then
    echo "coverage_gates.sh: --gates wants how many shards there are, not '${1:-}'" >&2
    return 2
  fi
  for (( k = 1; k <= $1; k++ )); do
    (
      cov_take_shard "$k" "$1" || exit
      cov_handed | sed "s/^/$k\t/"
      exit "${PIPESTATUS[0]}"
    ) || return
  done
}

_cov() { cov_measured 100 "$@"; }  # _cov <test-path>... <--cov=...>...

cov_measured() {  # cov_measured <percent the run is held to> <test-path>... <--cov=...>...
  local under="$1"
  shift
  _find_uv || return 2
  # quirk: pytest-xdist hands each worker a run of neighbouring tests and takes none back
  local split=()
  [ "$COV_INNER" -gt 1 ] && split=(-n "$COV_INNER" --maxschedchunk 1)
  # quirk: Coverage keeps one data file in the working directory, and two runs together overwrite it with no error
  local own="" rc
  if [ -z "${COVERAGE_FILE:-}" ]; then
    own="$(mktemp "${TMPDIR:-/tmp}/sift-cov.XXXXXX" 2>/dev/null)" || own="$PWD/.coverage.sift-cov.$$"
    export COVERAGE_FILE="$own"
  fi
  local more=()
  [ -n "${COV_PYTEST_ARGS:-}" ] && read -ra more <<<"$COV_PYTEST_ARGS"
  "$UV" run pytest "$@" "${split[@]}" "${more[@]}" --cov-branch --cov-report=term-missing --cov-fail-under="$under"
  rc=$?
  if [ -n "$own" ]; then
    unset COVERAGE_FILE
    rm -f "$own" "$own".*
  fi
  return "$rc"
}

_cov_ingress() { _cov src/sift/kernel/tests/test_long_ingress.py src/sift/kernel/tests/test_ingress.py src/sift/kernel/tests/test_diagnostic_levels.py src/sift/kernel/tests/test_warnings_worth_looking_at.py --cov=sift.kernel.ingress; }
_cov_jobs() {
  _cov src/sift/kernel/tests/test_the_task_queue_in_any_order.py src/sift/kernel/tests/test_every_cancel_tells_the_same.py src/sift/kernel/tests/test_frames_read.py src/sift/kernel/tests/test_ledger_presses.py src/sift/kernel/tests/test_a_full_database_disk.py src/sift/kernel/tests/test_a_press_goes_first.py src/sift/kernel/tests/test_jobs_pressed_plan.py src/sift/kernel/tests/test_ledger_stage_cost.py src/sift/kernel/tests/test_settle_outlasts_a_busy_database.py src/sift/kernel/tests/test_jobs.py src/sift/kernel/tests/test_jobs_settle.py src/sift/kernel/tests/test_job_tallies.py \
    src/sift/kernel/tests/test_job_plans.py src/sift/kernel/tests/test_foreground.py \
    src/sift/kernel/tests/test_jobs_workers.py src/sift/kernel/tests/test_jobs_reads.py \
    src/sift/kernel/tests/test_jobs_demand.py src/sift/kernel/tests/test_jobs_pace.py \
    src/sift/kernel/tests/test_jobs_controls.py src/sift/kernel/tests/test_jobs_pool.py \
    src/sift/kernel/tests/test_jobs_pool_ledger.py src/sift/kernel/tests/test_jobs_pool_waits.py src/sift/kernel/tests/test_ledger.py \
    src/sift/kernel/tests/test_ledger_elapsed.py \
    src/sift/kernel/tests/test_ledger_restart.py src/sift/kernel/tests/test_what_a_pause_covers.py \
    src/sift/kernel/tests/test_time_left.py \
    src/sift/kernel/tests/test_job_schedules.py src/sift/kernel/tests/test_switchboard.py \
    src/sift/kernel/tests/test_paging.py \
    src/sift/kernel/tests/test_task_timing.py src/sift/kernel/tests/test_task_state.py src/sift/kernel/tests/test_work_ahead.py \
    src/sift/kernel/tests/test_failure_words.py src/sift/kernel/tests/test_jobs_line.py \
    src/sift/kernel/tests/test_waiting_for_password.py src/sift/kernel/tests/test_history_pressed.py \
    src/sift/kernel/tests/test_jobs_carry_forward.py src/sift/kernel/tests/test_jobs_give_way.py src/sift/kernel/tests/test_jobs_storage_known.py \
    src/sift/kernel/tests/test_jobs_rollup.py src/sift/kernel/tests/test_jobs_weight.py \
    src/sift/kernel/tests/test_jobs_settles_sent_once.py \
    src/sift/kernel/tests/test_room_on_disk.py \
    src/sift/slices/workbench/tests/test_run_counts.py src/sift/slices/workbench/tests/test_ledger_route.py \
    src/sift/slices/performance/tests/test_run_report.py \
    src/sift/kernel/tests/test_a_healthy_job_is_never_taken.py \
    src/sift/kernel/tests/test_a_pressed_walk_is_served_first.py \
    src/sift/kernel/tests/test_jobs_a_pause_spares_watched_work.py \
    src/sift/kernel/tests/test_a_pause_reaches_running_work.py \
    src/sift/kernel/tests/test_a_stop_the_database_refuses.py \
    src/sift/kernel/tests/test_a_paused_pass_holds_its_products.py \
    src/sift/kernel/tests/test_a_worker_is_kept_for_short_walks.py \
    src/sift/kernel/tests/test_jobs_a_storage_that_stopped_answering.py \
    src/sift/kernel/tests/test_jobs_recorded.py src/sift/kernel/tests/test_jobs_how_a_run_ends.py \
    src/sift/kernel/tests/test_run_failures.py \
    src/sift/kernel/tests/test_file_gone.py src/sift/kernel/tests/test_jobs_pool_gone_copies.py \
    src/sift/slices/library_roots/tests/test_a_scan_of_a_removed_folder.py \
    src/sift/slices/library_roots/tests/test_a_file_that_moves_under_a_task.py \
    src/sift/slices/delete/tests/test_waiting_tasks_go_with_their_file.py \
    src/sift/slices/media_jobs/tests/test_working_figure.py \
    --cov=sift.kernel.content.live_kinds --cov=sift.kernel.jobs --cov=sift.kernel.paging --cov=sift.kernel.foreground
}
_cov_hardware() { _cov src/sift/kernel/tests/test_hardware.py --cov=sift.kernel.hardware; }
_cov_benchmarks() { _cov src/sift/kernel/tests/test_benchmarks.py --cov=sift.kernel.benchmarks; }
_cov_logs() { _cov src/sift/slices/logs/tests --cov=sift.slices.logs --cov=sift.logbundle; }
_cov_diagnosis() { _cov src/sift/slices/diagnosis/tests --cov=sift.slices.diagnosis; }
_cov_wiring() { _cov src/sift/kernel/tests/test_wiring.py src/sift/kernel/tests/test_secrets.py --cov=sift.kernel.wiring --cov=sift.kernel.secrets; }
_cov_countries() { _cov src/sift/slices/stash_boxes/tests/test_disagreement_words.py tests/gates/test_country_names_agree.py --cov=sift.kernel.countries; }
_cov_content() { _cov src/sift/kernel/tests/test_long_reads.py src/sift/kernel/tests/test_a_missing_copy_is_not_work.py src/sift/kernel/tests/test_a_walk_over_some_folders.py src/sift/kernel/tests/test_awaiting_fingerprint_plan.py src/sift/kernel/tests/test_content_present_copies.py src/sift/kernel/tests/test_pipeline_certainty.py src/sift/kernel/tests/test_a_page_of_moved_files.py src/sift/kernel/tests/test_a_bar_counts_one_set_of_files.py src/sift/slices/media_jobs/tests/test_what_waits_for_a_run.py src/sift/kernel/tests/test_content.py src/sift/kernel/tests/test_content_derivatives.py src/sift/kernel/tests/test_content_places.py src/sift/kernel/tests/test_content_share_confinement.py src/sift/kernel/tests/test_local_copies.py src/sift/kernel/tests/test_spool.py src/sift/kernel/tests/test_content_tables.py src/sift/kernel/tests/test_content_user_state.py src/sift/kernel/tests/test_content_stamps.py src/sift/kernel/tests/test_duplicates.py src/sift/kernel/tests/test_content_schema_baseline.py src/sift/kernel/tests/test_migration_helpers.py src/sift/kernel/tests/test_song_sources.py src/sift/kernel/tests/test_backlog_counts.py src/sift/kernel/tests/test_counts_held.py src/sift/kernel/tests/test_placeless.py src/sift/kernel/tests/test_still_there.py src/sift/kernel/tests/test_content_opened.py src/sift/kernel/tests/test_duplicate_groups.py src/sift/kernel/tests/test_stored_twice.py src/sift/kernel/tests/test_lacking_and_places.py --cov=sift.kernel.content.duplicate_groups --cov=sift.kernel.content.stored_twice --cov=sift.kernel.content.identity --cov=sift.kernel.content.placeless --cov=sift.kernel.content.still_there --cov=sift.kernel.content.opened --cov=sift.kernel.content.backlog --cov=sift.kernel.content.identity_arrivals --cov=sift.kernel.content.identity_counts --cov=sift.kernel.content.identity_derivatives --cov=sift.kernel.content.identity_fields --cov=sift.kernel.content.identity_models --cov=sift.kernel.content.identity_owed --cov=sift.kernel.content.identity_paths --cov=sift.kernel.content.identity_places --cov=sift.kernel.content.identity_local_copies --cov=sift.kernel.content.identity_probes --cov=sift.kernel.content.identity_store --cov=sift.kernel.content.identity_verdicts --cov=sift.kernel.content.hashing --cov=sift.kernel.content.schema --cov=sift.kernel.content.user_state --cov=sift.kernel.content.entity_state --cov=sift.kernel.content.duplicates --cov=sift.kernel.content.presence --cov=sift.kernel.migrations; }
_cov_library() {
  _cov src/sift/kernel/tests/test_library.py src/sift/slices/library_roots/tests/test_grants.py \
    src/sift/slices/library_roots/tests/test_arranging.py \
    src/sift/kernel/tests/test_library_grant_uses.py \
    src/sift/slices/library_roots/tests/test_relocating.py \
    src/sift/slices/library_roots/tests/test_folder_change_location.py \
    --cov=sift.kernel.content.library --cov=sift.kernel.content.files_in_folders --cov=sift.kernel.content.relocation \
    --cov=sift.kernel.content.dashboard_names
}
_cov_perceptual() { _cov src/sift/kernel/tests/test_perceptual.py --cov=sift.kernel.content.perceptual; }
_access_tests() { grep -lE 'sift\.kernel\.access' src/sift/kernel/tests/test_*.py; }
# shellcheck disable=SC2046  # one path per word; none of these paths holds a space
access_part() {  # access_part <k>
  cov_part access "$1" "$(cov_parts_of access)" \
    $(_access_tests) src/sift/slices/people/tests/test_site_merge.py \
    src/sift/slices/people/tests/test_merge.py src/sift/slices/people/tests/test_enrich.py \
    src/sift/slices/people/tests/test_merge_task.py \
    src/sift/slices/people/tests/test_delete_in_pages.py \
    src/sift/slices/people/tests/test_deleting_task.py \
    src/sift/slices/people/tests/test_facets.py src/sift/slices/sharing/tests/test_sharing.py \
    src/sift/slices/people/tests/test_facets_every_wall.py \
    src/sift/slices/sharing/tests/test_sharing_filed.py \
    src/sift/slices/swap/tests/test_weight.py src/sift/slices/swap/tests/test_refusal.py \
    src/sift/slices/stash_boxes/tests/test_creator_studios.py \
    src/sift/slices/stash_boxes/tests/test_api_links.py \
    src/sift/slices/faces/tests/test_each_look_on_history.py \
    src/sift/slices/faces/tests/test_known_people_page.py \
    src/sift/slices/workbench/tests/test_ledger_route.py src/sift/slices/songs/tests/test_songs.py \
    src/sift/slices/tags_ratings/tests/test_tag_tree.py \
    src/sift/slices/tags_ratings/tests/test_on_files.py \
    src/sift/slices/sharing/tests/test_sharing_selection.py \
    src/sift/slices/workbench/tests/test_history_page.py \
    src/sift/slices/photo_sets/tests/test_origin_step.py \
    src/sift/slices/download/tests/test_filed_by_id.py \
    src/sift/slices/watermarks/tests/test_filing.py src/sift/slices/stash_migration/tests/test_run.py \
    src/sift/slices/suggestions/tests/test_suggestions.py \
    src/sift/slices/search/tests/test_forget_gone.py \
    src/sift/slices/sharing/tests/test_sharing_group_things.py \
    src/sift/slices/sharing/tests/test_sharing_groups.py \
    src/sift/slices/sharing/tests/test_sharing_history.py \
    src/sift/slices/swap/tests/test_receipt_lists.py \
    src/sift/slices/swap/tests/test_a_folder_kept_from_swaps.py \
    src/sift/slices/swap/tests/test_history_words.py \
    src/sift/slices/faces/tests/test_export_waiting.py \
    src/sift/slices/people/tests/test_off_files_history.py \
    src/sift/slices/people/tests/test_on_files.py \
    src/sift/slices/people/tests/test_facets_added_and_asked.py \
    src/sift/slices/people/tests/test_merge_last_write.py \
    src/sift/slices/people/tests/test_counted_lines.py \
    src/sift/slices/photo_sets/tests/test_history.py \
    src/sift/slices/photo_sets/tests/test_one_press_one_line.py \
    src/sift/slices/photo_sets/tests/test_created_by_hand.py \
    src/sift/slices/photo_sets/tests/test_old_rows_still_read.py \
    src/sift/slices/backup/tests/test_restore_keeps_what_is_held_back.py \
    src/sift/slices/delete/tests/test_activity_line.py \
    src/sift/slices/browse/tests/test_facets.py \
    src/sift/slices/player/tests/test_stream.py \
    src/sift/slices/workbench/tests/test_run_counts.py \
    tests/integration/test_every_way_a_file_is_enriched_is_counted.py \
    src/sift/slices/organize/tests/test_batch.py \
    src/sift/slices/faces/tests/test_service_matching.py \
    src/sift/slices/workbench/tests/test_ledger_route.py \
    src/sift/slices/people/tests/test_usernames.py \
    src/sift/slices/faces/tests/test_named_new_person.py \
    src/sift/slices/library_roots/tests/test_a_removed_library_folder_keeps_its_files_held.py \
    src/sift/slices/people/tests/test_whole_selection.py \
    src/sift/slices/people/tests/test_merge_counts.py \
    src/sift/slices/tags_ratings/tests/test_whole_selection.py \
    --cov=sift.kernel.access
}
_cov_access_1() { access_part 1; }
_cov_access_2() { access_part 2; }
_cov_access_3() { access_part 3; }
_cov_access_4() { access_part 4; }
_cov_access_5() { access_part 5; }
_cov_mp4() { _cov src/sift/kernel/tests/test_mp4.py --cov=sift.kernel.mp4; }

_cov_subprocess() { _cov src/sift/kernel/tests/test_subprocess_confine_long.py src/sift/kernel/tests/test_subprocess_peak.py src/sift/kernel/tests/test_subprocess.py src/sift/kernel/tests/test_background_priority.py src/sift/kernel/tests/test_a_background_child_is_behind.py src/sift/kernel/tests/test_denied_formats.py src/sift/kernel/tests/test_subprocess_confine.py src/sift/kernel/tests/test_a_tool_lets_go_of_its_input.py src/sift/kernel/tests/test_file_holders.py src/sift/kernel/tests/test_background_group.py --cov=sift.kernel.file_holders --cov=sift.kernel.background_group --cov=sift.kernel.thread_marks --cov=sift.kernel.subprocess --cov=sift.kernel.subprocess_priority --cov=sift.kernel.long_lived --cov=sift.kernel.subprocess_jobs --cov=sift.kernel.subprocess_policy --cov=sift.kernel.subprocess_confine --cov=sift.kernel.subprocess_capture; }
_cov_public_net() { _cov src/sift/kernel/tests/test_public_net.py --cov=sift.kernel.public_net; }
_cov_ports() { _cov src/sift/kernel/tests/test_ports.py --cov=sift.kernel.ports; }
_cov_serving() { _cov src/sift/kernel/tests/test_serving.py --cov=sift.kernel.serving; }
_cov_covers() {
  _cov src/sift/kernel/tests/test_covers.py src/sift/kernel/tests/test_cover_frame.py \
    src/sift/kernel/tests/test_covers_history.py src/sift/slices/people/tests/test_cover_one_read.py \
    src/sift/kernel/tests/test_covers_sweep.py \
    src/sift/slices/workbench/tests/test_ledger_lines.py \
    src/sift/slices/people/tests/test_history_runs.py --cov=sift.kernel.covers
}
_cov_site_icons() { _cov src/sift/kernel/tests/test_site_icons.py --cov=sift.kernel.site_icons; }
_cov_svg_raster() { _cov src/sift/kernel/tests/test_svg_raster.py --cov=sift.kernel.svg_raster; }
_cov_sorting() { _cov src/sift/kernel/tests/test_sorting.py --cov=sift.kernel.sorting; }
_cov_cache_stamp() { _cov src/sift/kernel/tests/test_cache_stamp.py --cov=sift.kernel.cache_stamp; }
_cov_changes() { _cov src/sift/kernel/tests/test_changes.py src/sift/kernel/tests/test_changes_told_whole.py src/sift/kernel/tests/test_shown_to.py --cov=sift.kernel.changes --cov=sift.kernel.audience; }
_cov_download() { _cov src/sift/slices/download/tests --cov=sift.slices.download; }
_cov_tunnels() {
  _cov src/sift/kernel/tests/test_tunnels_process.py src/sift/kernel/tests/test_tunnels_store.py \
    src/sift/kernel/tests/test_tunnels_egress.py src/sift/kernel/tests/test_tunnels_natpmp.py \
    src/sift/kernel/tests/test_tunnels_schema.py src/sift/kernel/tests/test_tunnels_client.py \
    --cov=sift.kernel.tunnels
}
_cov_partial_write() {
  _cov src/sift/kernel/tests/test_partial_write.py --cov=sift.kernel.partial_write
}
_cov_reach() { _cov src/sift/kernel/tests/test_reach.py --cov=sift.kernel.reach; }
_cov_kernel_client() { _cov src/sift/kernel/tests/test_client.py --cov=sift.kernel.client; }
_cov_kernel_photo_sets() {
  _cov src/sift/slices/photo_sets/tests/test_derive.py --cov=sift.kernel.photo_sets
}
_cov_presses() { _cov src/sift/kernel/tests/test_history_pressed.py --cov=sift.kernel.presses; }
_cov_use_history() {
  _cov src/sift/slices/insights/tests/test_capture.py \
    src/sift/slices/player/tests/test_sitting_capture.py --cov=sift.kernel.use_history
}
_cov_urls() { _cov src/sift/kernel/tests/test_urls.py --cov=sift.kernel.urls; }
_cov_enrichment() { _cov src/sift/kernel/tests/test_enrichment.py --cov=sift.kernel.enrichment; }
_cov_composition() { _cov src/sift/kernel/tests/test_composition.py --cov=sift.composition; }
_cov_ratelimit() { _cov src/sift/slices/download/tests/test_ratelimit.py --cov=sift.kernel.ratelimit; }
_cov_secret_store() { _cov src/sift/slices/download/tests/test_secrets.py --cov=sift.kernel.secret_store; }
_cov_stash_boxes() { _cov src/sift/slices/stash_boxes/tests --cov=sift.slices.stash_boxes; }
_cov_capture() { _cov src/sift/slices/capture/tests --cov=sift.slices.capture; }
_cov_browse() { _cov src/sift/slices/browse/tests --cov=sift.slices.browse; }
_cov_player() { _cov src/sift/slices/player/tests --cov=sift.slices.player; }
_cov_library_roots() { _cov src/sift/slices/library_roots/tests --cov=sift.slices.library_roots; }
_cov_delete() { _cov src/sift/slices/delete/tests --cov=sift.slices.delete; }
_cov_tags_ratings() { _cov src/sift/slices/tags_ratings/tests --cov=sift.slices.tags_ratings; }
_cov_auth() { _cov src/sift/slices/auth/tests --cov=sift.slices.auth; }
_cov_front_door() { _cov src/sift/kernel/tests/test_front_door.py src/sift/slices/auth/tests/test_from_outside.py src/sift/kernel/tests/test_body_cap.py --cov=sift.kernel.front_door --cov=sift.kernel.body_cap; }
_cov_sharing() { _cov src/sift/slices/sharing/tests --cov=sift.slices.sharing; }
people_part() { cov_part people "$1" "$(cov_parts_of people)" src/sift/slices/people/tests --cov=sift.slices.people; }
_cov_people_1() { people_part 1; }
_cov_people_2() { people_part 2; }
_cov_collections() { _cov src/sift/slices/collections/tests --cov=sift.slices.collections; }
_cov_dedup() { _cov src/sift/slices/dedup/tests --cov=sift.slices.dedup --cov=sift.kernel.content.extra_copies; }
_cov_photo_sets() { _cov src/sift/slices/photo_sets/tests --cov=sift.slices.photo_sets; }
_cov_music() { _cov src/sift/slices/music/tests --cov=sift.slices.music; }
_cov_songs() { _cov src/sift/kernel/tests/test_songs.py src/sift/kernel/tests/test_song_sources.py src/sift/slices/songs/tests src/sift/slices/music/tests/test_names.py --cov=sift.kernel.content.songs --cov=sift.slices.songs; }
_cov_swap() { _cov src/sift/slices/swap/tests --cov=sift.slices.swap; }
_cov_desktop() { _cov src/sift/slices/desktop/tests --cov=sift.slices.desktop; }
_cov_machine_acts() { _cov src/sift/kernel/tests/test_machine_acts.py --cov=sift.kernel.machine_acts; }
_cov_watermarks() { _cov src/sift/slices/watermarks/tests --cov=sift.slices.watermarks; }
_cov_tasks() { _cov src/sift/slices/tasks/tests --cov=sift.slices.tasks; }
_cov_loops() { _cov src/sift/slices/loops/tests --cov=sift.slices.loops; }
_cov_records() { _cov src/sift/slices/records/tests --cov=sift.slices.records; }
_cov_related() { _cov src/sift/slices/related/tests --cov=sift.slices.related; }
_cov_archives() { _cov src/sift/kernel/tests/test_archives.py src/sift/kernel/tests/test_local_copies.py --cov=sift.kernel.archives; }
_cov_importing() { _cov src/sift/slices/importing/tests --cov=sift.slices.importing; }
_cov_suggestions() { _cov src/sift/slices/suggestions/tests --cov=sift.slices.suggestions; }
_cov_organize() {
  _cov src/sift/slices/organize/tests src/sift/slices/library_roots/tests/test_scan_beside_a_move.py \
    src/sift/slices/library_roots/tests/test_folder_change_location.py \
    src/sift/slices/library_roots/tests/test_archive_moves.py \
    src/sift/slices/library_roots/tests/test_a_move_changes_nothing_but_the_location.py \
    --cov=sift.slices.organize --cov=sift.kernel.content.transfers --cov=sift.kernel.uncached \
    --cov=sift.kernel.content.rehoming
}
_cov_vault() { _cov src/sift/slices/vault/tests --cov=sift.slices.vault; }
_cov_search() { _cov src/sift/slices/search/tests --cov=sift.slices.search; }
_cov_backup() { _cov src/sift/slices/backup/tests --cov=sift.slices.backup; }
_cov_destination() { _cov src/sift/slices/capture/tests/test_pipeline.py src/sift/slices/download/tests/test_jobs.py src/sift/slices/download/tests/test_jobs_landing.py --cov=sift.kernel.destination; }
_cov_naming() { _cov src/sift/kernel/tests/test_naming.py src/sift/slices/download/tests/test_naming.py src/sift/slices/download/tests/test_naming_words.py --cov=sift.kernel.naming; }
_cov_stash_migration() { _cov src/sift/slices/stash_migration/tests --cov=sift.slices.stash_migration; }
_cov_update_notify() { _cov src/sift/slices/update_notify/tests --cov=sift.slices.update_notify; }
_cov_messages() { _cov src/sift/slices/messages/tests --cov=sift.slices.messages --cov=sift.kernel.messages; }
_cov_performance() { _cov src/sift/slices/performance/tests --cov=sift.slices.performance; }
faces_part() { cov_part faces "$1" "$(cov_parts_of faces)" src/sift/slices/faces/tests --cov=sift.slices.faces; }
_cov_faces_1() { faces_part 1; }
_cov_faces_2() { faces_part 2; }
_cov_tidy() { _cov src/sift/slices/tidy/tests --cov=sift.slices.tidy; }
_cov_theming() { _cov src/sift/slices/theming/tests --cov=sift.slices.theming; }
_cov_settings_hub() { _cov src/sift/slices/settings_hub/tests src/sift/slices/auth/tests/test_from_outside.py --cov=sift.slices.settings_hub; }
_cov_media_jobs() { _cov src/sift/slices/media_jobs/tests --cov=sift.slices.media_jobs; }
_cov_live() { _cov src/sift/slices/live/tests --cov=sift.slices.live; }
_cov_kernel_tidy() { _cov src/sift/kernel/tests/test_tidy.py --cov=sift.kernel.tidy; }
_cov_forgetting() { _cov src/sift/kernel/tests/test_forgetting.py --cov=sift.kernel.forgetting; }
_cov_selections() {
  _cov src/sift/kernel/tests/test_selections.py --cov=sift.kernel.selections
}
_cov_chromaprint() { _cov src/sift/kernel/tests/test_chromaprint.py --cov=sift.kernel.chromaprint; }
_cov_landing() { _cov src/sift/kernel/tests/test_landing.py --cov=sift.kernel.landing; }
_cov_ml() {
  _cov src/sift/kernel/tests/test_ml.py src/sift/kernel/tests/test_child.py src/sift/kernel/tests/test_child_relay_wide_records.py src/sift/kernel/tests/test_step_workers_job.py src/sift/kernel/tests/test_step_workers_priority.py src/sift/kernel/tests/test_child_relay_text.py src/sift/kernel/tests/test_steps.py src/sift/kernel/tests/test_shared.py src/sift/kernel/tests/test_accel.py src/sift/kernel/tests/test_model_store.py src/sift/kernel/tests/test_gather.py src/sift/kernel/tests/test_model_waits.py src/sift/kernel/tests/test_tuned.py --cov=sift.kernel.ml
}
_cov_semantic() { _cov src/sift/slices/semantic/tests --cov=sift.slices.semantic; }
_cov_jpeg_turn() { _cov src/sift/kernel/tests/test_jpeg_turn.py src/sift/slices/media_jobs/tests/test_orientation.py --cov=sift.kernel.jpeg_turn; }
_cov_media_edit() { _cov src/sift/slices/media_edit/tests --cov=sift.slices.media_edit; }
_cov_filenames() { _cov src/sift/kernel/tests/test_filenames.py --cov=sift.kernel.filenames; }

_cov_workbench() {
  _cov src/sift/slices/workbench/tests src/sift/slices/people/tests/test_history_runs.py \
    --cov=sift.slices.workbench
}
_cov_db() {
  _cov src/sift/kernel/tests/test_db_write_turn.py src/sift/kernel/tests/test_db_invariants_in_order.py src/sift/kernel/tests/test_db_readers_open_one_at_a_time.py src/sift/kernel/tests/test_db_steps_beside_the_check.py src/sift/kernel/tests/test_db_steps_go_back_whole.py src/sift/kernel/tests/test_diagnostic_levels.py src/sift/kernel/tests/test_db_statistics_between_writes.py src/sift/kernel/tests/test_db.py src/sift/kernel/tests/test_db_upkeep.py src/sift/kernel/tests/test_db_readers_in_turn.py src/sift/kernel/tests/test_db_statistics_stale.py src/sift/kernel/tests/test_db_statistics_of_search.py src/sift/kernel/tests/test_db_lead_and_inline_reads.py \
    src/sift/kernel/tests/test_db_writer_held.py --cov=sift.kernel.db_writer \
    src/sift/kernel/tests/test_db_steps.py \
    src/sift/kernel/tests/test_library_preflight.py src/sift/kernel/tests/test_db_blocking.py \
    src/sift/kernel/tests/test_baseline_refusal.py src/sift/kernel/tests/test_db_inline_schema.py \
    src/sift/kernel/tests/test_db_damage.py src/sift/kernel/tests/test_db_statistics_together.py \
    src/sift/kernel/tests/test_db_behind_start.py src/sift/kernel/tests/test_db_close_while_opening.py \
    src/sift/kernel/tests/test_db_statistics_behind_start.py src/sift/kernel/tests/test_db_functions.py \
    src/sift/kernel/tests/test_db_first_open.py src/sift/kernel/tests/test_a_write_asks_once.py src/sift/kernel/tests/test_db_read_given_up.py \
    --cov=sift.kernel.db_functions --cov=sift.kernel.db --cov=sift.kernel.db_inline_reads --cov=sift.kernel.db_base --cov=sift.kernel.db_boot --cov=sift.kernel.db_library \
    --cov=sift.kernel.db_readers --cov=sift.kernel.db_schema --cov=sift.kernel.db_judged --cov=sift.kernel.db_statistics --cov=sift.kernel.db_capabilities --cov=sift.kernel.db_hooks --cov=sift.kernel.db_upkeep \
    --cov=sift.kernel.db_damage --cov=sift.kernel.db_engine --cov=sift.kernel.db_repair \
    --cov=sift.kernel.db_repair_run
}
_cov_db_held() { _cov src/sift/kernel/tests/test_db_held.py src/sift/kernel/tests/test_db_read_given_up.py --cov=sift.kernel.db_held; }
_cov_db_two_texts() { _cov src/sift/kernel/tests/test_db_two_texts.py --cov=sift.kernel.db_two_texts; }
_cov_db_memory_counter() { _cov src/sift/kernel/tests/test_db_memory_counter.py --cov=sift.kernel.db_memory_counter; }
_cov_kept_from() { _cov src/sift/slices/library_roots/tests/test_a_move_leaves_no_old_place.py --cov=sift.kernel.content.kept_from; }
_cov_log() { _cov src/sift/kernel/tests/test_log.py src/sift/kernel/tests/test_redaction.py --cov=sift.kernel.log --cov=sift.kernel.redaction; }
_cov_listener() { _cov src/sift/kernel/tests/test_listener.py --cov=sift.kernel.listener; }
_cov_version() { _cov src/sift/kernel/tests/test_version.py --cov=sift.kernel.version; }
_cov_attention() { _cov src/sift/kernel/tests/test_attention.py --cov=sift.kernel.attention; }
_cov_device_load() { _cov src/sift/kernel/tests/test_device_load.py --cov=sift.kernel.device_load; }
_cov_when() { _cov src/sift/kernel/tests/test_when.py --cov=sift.kernel.when; }
_cov_places() { _cov src/sift/kernel/tests/test_places.py src/sift/kernel/tests/test_places_served.py src/sift/kernel/tests/test_places_kept.py --cov=sift.kernel.places --cov=sift.kernel.places_kept --cov=sift.kernel.places_pictures --cov=sift.kernel.places_served; }
_cov_heif() { _cov src/sift/kernel/tests/test_heif.py --cov=sift.kernel.heif; }
_cov_whole_file() { _cov src/sift/kernel/tests/test_whole_file.py --cov=sift.kernel.whole_file; }
_cov_cover_frame() { _cov src/sift/kernel/tests/test_cover_frame.py --cov=sift.kernel.cover_frame; }
_cov_sql_splice() { _cov src/sift/kernel/tests/test_sql_splice.py --cov=sift.kernel.sql_splice; }
_cov_being_deleted() { _cov src/sift/kernel/tests/test_being_deleted.py --cov=sift.kernel.being_deleted; }
_cov_diagnostics() { _cov src/sift/kernel/tests/test_diagnostics.py --cov=sift.kernel.diagnostics --cov=sift.kernel.crash_record; }
_cov_tree() { _cov src/sift/kernel/tests/test_tree.py src/sift/kernel/tests/test_folder_given.py --cov=sift.kernel.content.tree --cov=sift.kernel.content.folder_given; }
_cov_package() { _cov tests/gates/test_numeric_threads_are_pinned.py --cov --cov-config=scripts/coverage_package.ini; }
_cov_kernel_workbench() { _cov src/sift/kernel/tests/test_workbench.py src/sift/kernel/tests/test_workbench_one_survey.py --cov=sift.kernel.workbench; }
_cov_ledger() {
  _cov src/sift/kernel/tests/test_ledger_door.py src/sift/kernel/tests/test_ledger_taken_back.py \
    src/sift/kernel/tests/test_ledger_under.py \
    src/sift/kernel/tests/test_press_on_many_files.py --cov=sift.kernel.ledger --cov=sift.kernel.vocabulary
}
_cov_theater() { _cov src/sift/slices/theater/tests --cov=sift.slices.theater; }
_cov_remote() { _cov src/sift/slices/remote/tests --cov=sift.slices.remote; }
_cov_insights() { _cov src/sift/slices/insights/tests --cov=sift.slices.insights; }
_cov_view_rule() { _cov src/sift/slices/player/tests/test_policy.py --cov=sift.kernel.content.view_rule; }

_cov_budget() { _cov src/sift/kernel/tests/test_budget.py --cov=sift.kernel.budget; }
_cov_settings() { _cov src/sift/kernel/tests/test_config.py --cov=sift.kernel.config; }
_cov_log_settings() { _cov src/sift/kernel/tests/test_log_settings.py --cov=sift.kernel.log_settings; }
_cov_http() { _cov src/sift/kernel/tests/test_http.py --cov=sift.kernel.http; }
_cov_refused() { _cov src/sift/kernel/tests/test_refused.py --cov=sift.kernel.refused; }
_cov_told_outside() { _cov src/sift/kernel/tests/test_told_outside.py --cov=sift.kernel.told_outside; }
_cov_wire() { _cov src/sift/kernel/tests/test_wire.py src/sift/kernel/tests/test_wire_admin_reads.py --cov=sift.kernel.wire; }
_cov_ids() { _cov src/sift/kernel/tests/test_ids.py --cov=sift.kernel.ids; }
_cov_lifecycle() { _cov src/sift/kernel/tests/test_lifecycle.py --cov=sift.kernel.lifecycle; }
_cov_paths() { _cov src/sift/kernel/tests/test_paths.py src/sift/kernel/tests/test_long_paths.py --cov=sift.kernel.paths --cov=sift.kernel.long_paths; }
_cov_fetch() { _cov src/sift/kernel/tests/test_fetch.py --cov=sift.kernel.fetch; }
_cov_system_proxy() { _cov src/sift/kernel/tests/test_system_proxy.py --cov=sift.kernel.system_proxy --cov=sift.kernel.system_proxy_windows; }
_cov_connections() { _cov src/sift/kernel/tests/test_connections.py --cov=sift.kernel.connections; }
_cov_sampling() { _cov src/sift/kernel/tests/test_sampling.py --cov=sift.kernel.sampling; }
_cov_seams() { _cov src/sift/kernel/tests/test_seams.py --cov=sift.kernel.seams; }
_cov_settings_registry() {
  _cov src/sift/kernel/tests/test_settings_registry.py --cov=sift.kernel.settings_registry
}
_cov_text() { _cov src/sift/kernel/tests/test_text.py --cov=sift.kernel.text; }
_cov_threads() { _cov src/sift/kernel/tests/test_threads.py --cov=sift.kernel.threads; }
_cov_measured() { _cov src/sift/kernel/tests/test_measured.py --cov=sift.kernel.measured; }
_cov_lanes() { _cov src/sift/kernel/tests/test_lanes.py src/sift/kernel/tests/test_lanes_a_read_given_up.py src/sift/kernel/tests/test_lanes_no_progress.py src/sift/kernel/tests/test_lanes_which_storage.py src/sift/kernel/tests/test_lanes_claimed_ahead.py --cov=sift.kernel.lanes; }
_cov_storage_memory() { _cov src/sift/kernel/tests/test_storage_memory.py --cov=sift.kernel.storage_memory; }
_cov_memo() { _cov src/sift/kernel/tests/test_memo.py src/sift/slices/semantic/tests/test_search.py --cov=sift.kernel.memo; }
_cov_webp() { _cov src/sift/kernel/tests/test_webp.py --cov=sift.kernel.webp; }
_cov_kernel_records() { _cov src/sift/kernel/tests/test_records.py src/sift/kernel/tests/test_wire_admin_reads.py --cov=sift.kernel.records --cov=sift.kernel.records_registry --cov=sift.kernel.records_found; }
_cov_kernel_where() { _cov src/sift/kernel/tests/test_where.py --cov=sift.kernel.where; }
_cov_storage_waits() { _cov src/sift/kernel/tests/test_storage_waits.py src/sift/kernel/tests/test_long_paths.py --cov=sift.kernel.storage_waits; }
_cov_mounts() { _cov src/sift/kernel/tests/test_mounts.py --cov=sift.kernel.content.mounts; }
_cov_numbers() { _cov src/sift/kernel/tests/test_numbers.py --cov=sift.kernel.numbers; }
_cov_sizes() { _cov src/sift/kernel/tests/test_sizes.py --cov=sift.kernel.sizes; }
_cov_attribution() { _cov src/sift/kernel/tests/test_attribution.py --cov=sift.kernel.attribution --cov=sift.kernel.filed_showing_others; }
_cov_media() { _cov src/sift/kernel/tests/test_media.py src/sift/kernel/tests/test_denied_formats.py src/sift/kernel/tests/test_media_refusals.py src/sift/kernel/tests/test_moments.py src/sift/kernel/tests/test_moving_stream.py src/sift/kernel/tests/test_media_colour.py src/sift/kernel/tests/test_media_seek.py src/sift/kernel/tests/test_spool.py src/sift/kernel/tests/test_media_stills.py src/sift/kernel/tests/test_media_buffers.py src/sift/kernel/tests/test_media_shape.py --cov=sift.kernel.media --cov=sift.kernel.media_buffers --cov=sift.kernel.media_shape --cov=sift.kernel.media_stills --cov=sift.kernel.media_seek --cov=sift.kernel.media_share --cov=sift.kernel.media_card --cov=sift.kernel.media_refusals --cov=sift.kernel.media_frames --cov=sift.kernel.media_sources; }
_cov_library_write() {
  _cov src/sift/kernel/tests/test_library_write_unanswered.py \
    src/sift/slices/delete/tests/test_a_folder_that_takes_nothing_new.py \
    src/sift/slices/library_roots/tests/test_arranging.py --cov=sift.kernel.library_write
}
_cov_client() {
  _cov tests/integration/test_client.py tests/integration/test_security_headers.py \
    src/sift/kernel/tests/test_client_types.py --cov=sift.client
}
_cov_main() {
  _cov src/sift/kernel/tests/test_main.py src/sift/kernel/tests/test_main_wiring.py \
    src/sift/kernel/tests/test_main_wiring_beat.py src/sift/kernel/tests/test_main_wiring_passes.py \
    src/sift/kernel/tests/test_main_wiring_division.py \
    src/sift/kernel/tests/test_main_wiring_tasks.py src/sift/kernel/tests/test_main_wiring_dry_runs.py \
    src/sift/kernel/tests/test_main_wiring_stash_doors.py src/sift/kernel/tests/test_main_wiring_held_off.py \
    src/sift/kernel/tests/test_main_wiring_folder_names.py src/sift/kernel/tests/test_main_wiring_seams.py \
    tests/gates/test_read_only_start.py src/sift/kernel/tests/test_decoy_ahead.py \
    src/sift/kernel/tests/test_boot_after_ready.py src/sift/kernel/tests/test_main_wiring_automatic.py \
    src/sift/kernel/tests/test_main_wiring_older.py \
    src/sift/kernel/tests/test_library_preflight.py \
    src/sift/kernel/tests/test_job_schedules.py \
    tests/integration/test_clean_shutdown.py --cov=sift.main --cov=sift.wiring
}

COV_LABELS=(
  "coverage: destination gate"
  "coverage: naming gate"
  "coverage: stash migration gate"
  "coverage: ingress gate"
  "coverage: job queue gate"
  "coverage: hardware probe gate"
  "coverage: scan benchmarks gate"
  "coverage: logs slice gate"
  "coverage: diagnostics recorder gate"
  "coverage: content identity gate"
  "coverage: library store gate"
  "coverage: perceptual hash gate"
  "coverage: access rules gate, part 1 of 5"
  "coverage: access rules gate, part 2 of 5"
  "coverage: access rules gate, part 3 of 5"
  "coverage: access rules gate, part 4 of 5"
  "coverage: access rules gate, part 5 of 5"
  "coverage: wiring and secrets gate"
  "coverage: subprocess gate"
  "coverage: public net gate"
  "coverage: port holder gate"
  "coverage: download slice gate"
  "coverage: tunnels gate"
  "coverage: capture gate"
  "coverage: conditional-request gate"
  "coverage: entity cover gate"
  "coverage: site icons gate"
  "coverage: svg raster gate"
  "coverage: name ordering gate"
  "coverage: cache stamp gate"
  "coverage: change bus gate"
  "coverage: mp4 index gate"
  "coverage: browse slice gate"
  "coverage: player slice gate"
  "coverage: library slice gate"
  "coverage: delete gate"
  "coverage: auth slice gate"
  "coverage: front door gate"
  "coverage: sharing slice gate"
  "coverage: tags/ratings gate"
  "coverage: people slice gate, part 1 of 2"
  "coverage: people slice gate, part 2 of 2"
  "coverage: collections slice gate"
  "coverage: photo sets slice gate"
  "coverage: music slice gate"
  "coverage: songs gate"
  "coverage: swap slice gate"
  "coverage: desktop slice gate"
  "coverage: machine acts gate"
  "coverage: watermarks slice gate"
  "coverage: loops slice gate"
  "coverage: records slice gate"
  "coverage: related slice gate"
  "coverage: archives gate"
  "coverage: dedup slice gate"
  "coverage: importing slice gate"
  "coverage: suggestions slice gate"
  "coverage: organize slice gate"
  "coverage: vault slice gate"
  "coverage: search slice gate"
  "coverage: backup slice gate"
  "coverage: update notify gate"
  "coverage: messages gate"
  "coverage: performance slice gate"
  "coverage: faces slice gate, part 1 of 2"
  "coverage: faces slice gate, part 2 of 2"
  "coverage: theming slice gate"
  "coverage: settings hub gate"
  "coverage: media jobs gate"
  "coverage: live slice gate"
  "coverage: tidy slice gate"
  "coverage: tidy kernel gate"
  "coverage: forgetting gate"
  "coverage: selections gate"
  "coverage: chromaprint gate"
  "coverage: landing gate"
  "coverage: model runtime gate"
  "coverage: semantic slice gate"
  "coverage: jpeg turn gate"
  "coverage: compress slice gate"
  "coverage: filename rules gate"
  "coverage: workbench slice gate"
  "coverage: workbench kernel gate"
  "coverage: ledger door gate"
  "coverage: theater slice gate"
  "coverage: remote slice gate"
  "coverage: insights slice gate"
  "coverage: view rule gate"
  "coverage: database kernel gate"
  "coverage: logging kernel gate"
  "coverage: listener gate"
  "coverage: diagnostics kernel gate"
  "coverage: folder tree gate"
  "coverage: package settings gate"
  "coverage: machine budget gate"
  "coverage: settings/config gate"
  "coverage: log settings gate"
  "coverage: http contract gate"
  "coverage: refused gate"
  "coverage: told outside gate"
  "coverage: wire base gate"
  "coverage: enrichment rules gate"
  "coverage: composition gate"
  "coverage: identifiers gate"
  "coverage: path confinement gate"
  "coverage: resumable fetch gate"
  "coverage: system proxy gate"
  "coverage: connection bounds gate"
  "coverage: frame sampling gate"
  "coverage: seams gate"
  "coverage: settings registry gate"
  "coverage: text folding gate"
  "coverage: thread pools gate"
  "coverage: measured numbers gate"
  "coverage: storage lanes gate"
  "coverage: storage memory gate"
  "coverage: answer memo gate"
  "coverage: animated webp gate"
  "coverage: field registry gate"
  "coverage: kernel where gate"
  "coverage: storage waits gate"
  "coverage: mount kind gate"
  "coverage: number parsing gate"
  "coverage: size wording gate"
  "coverage: folder attribution gate"
  "coverage: ffmpeg seam gate"
  "coverage: library write shapes gate"
  "coverage: browser client gate"
  "coverage: partial write gate"
  "coverage: url normaliser gate"
  "coverage: host pacing gate"
  "coverage: secret store gate"
  "coverage: stash-boxes gate"
  "coverage: application assembly gate"
  "coverage: restart lifecycle gate"
  "coverage: version gate"
  "coverage: attention gate"
  "coverage: device load gate"
  "coverage: machine clock gate"
  "coverage: location door gate"
  "coverage: heif door gate"
  "coverage: whole file gate"
  "coverage: cover frame gate"
  "coverage: sql splice gate"
  "coverage: being deleted gate"
  "coverage: tasks slice gate"
  "coverage: country names gate"
  "coverage: reach gate"
  "coverage: request client gate"
  "coverage: photo set floor gate"
  "coverage: pass presses gate"
  "coverage: use history gate"
  "coverage: held read gate"
  "coverage: two texts gate"
  "coverage: memory counter gate"
  "coverage: kept from gate"
)
COV_FNS=(
  _cov_destination
  _cov_naming
  _cov_stash_migration
  _cov_ingress
  _cov_jobs
  _cov_hardware
  _cov_benchmarks
  _cov_logs
  _cov_diagnosis
  _cov_content
  _cov_library
  _cov_perceptual
  _cov_access_1
  _cov_access_2
  _cov_access_3
  _cov_access_4
  _cov_access_5
  _cov_wiring
  _cov_subprocess
  _cov_public_net
  _cov_ports
  _cov_download
  _cov_tunnels
  _cov_capture
  _cov_serving
  _cov_covers
  _cov_site_icons
  _cov_svg_raster
  _cov_sorting
  _cov_cache_stamp
  _cov_changes
  _cov_mp4
  _cov_browse
  _cov_player
  _cov_library_roots
  _cov_delete
  _cov_auth
  _cov_front_door
  _cov_sharing
  _cov_tags_ratings
  _cov_people_1
  _cov_people_2
  _cov_collections
  _cov_photo_sets
  _cov_music
  _cov_songs
  _cov_swap
  _cov_desktop
  _cov_machine_acts
  _cov_watermarks
  _cov_loops
  _cov_records
  _cov_related
  _cov_archives
  _cov_dedup
  _cov_importing
  _cov_suggestions
  _cov_organize
  _cov_vault
  _cov_search
  _cov_backup
  _cov_update_notify
  _cov_messages
  _cov_performance
  _cov_faces_1
  _cov_faces_2
  _cov_theming
  _cov_settings_hub
  _cov_media_jobs
  _cov_live
  _cov_tidy
  _cov_kernel_tidy
  _cov_forgetting
  _cov_selections
  _cov_chromaprint
  _cov_landing
  _cov_ml
  _cov_semantic
  _cov_jpeg_turn
  _cov_media_edit
  _cov_filenames
  _cov_workbench
  _cov_kernel_workbench
  _cov_ledger
  _cov_theater
  _cov_remote
  _cov_insights
  _cov_view_rule
  _cov_db
  _cov_log
  _cov_listener
  _cov_diagnostics
  _cov_tree
  _cov_package
  _cov_budget
  _cov_settings
  _cov_log_settings
  _cov_http
  _cov_refused
  _cov_told_outside
  _cov_wire
  _cov_enrichment
  _cov_composition
  _cov_ids
  _cov_paths
  _cov_fetch
  _cov_system_proxy
  _cov_connections
  _cov_sampling
  _cov_seams
  _cov_settings_registry
  _cov_text
  _cov_threads
  _cov_measured
  _cov_lanes
  _cov_storage_memory
  _cov_memo
  _cov_webp
  _cov_kernel_records
  _cov_kernel_where
  _cov_storage_waits
  _cov_mounts
  _cov_numbers
  _cov_sizes
  _cov_attribution
  _cov_media
  _cov_library_write
  _cov_client
  _cov_partial_write
  _cov_urls
  _cov_ratelimit
  _cov_secret_store
  _cov_stash_boxes
  _cov_main
  _cov_lifecycle
  _cov_version
  _cov_attention
  _cov_device_load
  _cov_when
  _cov_places
  _cov_heif
  _cov_whole_file
  _cov_cover_frame
  _cov_sql_splice
  _cov_being_deleted
  _cov_tasks
  _cov_countries
  _cov_reach
  _cov_kernel_client
  _cov_kernel_photo_sets
  _cov_presses
  _cov_use_history
  _cov_db_held
  _cov_db_two_texts
  _cov_db_memory_counter
  _cov_kept_from
)

if [ "${#COV_LABELS[@]}" -ne "${#COV_FNS[@]}" ]; then
  echo "coverage_gates.sh: ${#COV_LABELS[@]} labels but ${#COV_FNS[@]} gates, so one of them is missing" >&2
  exit 2
fi

COV_SECONDS_FILE="${COV_SECONDS_FILE:-scripts/coverage_gate_seconds.tsv}"

cov_take_shard() {  # cov_take_shard K N
  local k="$1" n="$2" i
  if ! [[ "$k" =~ ^[0-9]+$ && "$n" =~ ^[0-9]+$ ]] || [ "$n" -lt 1 ] || [ "$k" -lt 1 ] || [ "$k" -gt "$n" ]; then
    echo "coverage_gates.sh: --shard wants K/N with 1 <= K <= N, not $k/$n" >&2
    return 2
  fi

  local -A recorded=()
  local seconds label known=()
  if [ -r "$COV_SECONDS_FILE" ]; then
    while IFS=$'\t' read -r seconds label; do
      label="${label%$'\r'}"
      [[ "$seconds" =~ ^[0-9]+$ ]] || continue
      recorded["$label"]="$seconds"
      known+=("$seconds")
    done < "$COV_SECONDS_FILE"
  fi
  local middle=60
  if [ "${#known[@]}" -gt 0 ]; then
    local sorted=()
    mapfile -t sorted < <(printf '%s\n' "${known[@]}" | sort -n)
    middle="${sorted[$(( ${#sorted[@]} / 2 ))]}"
  fi

  local order=()
  mapfile -t order < <(
    for (( i = 0; i < ${#COV_LABELS[@]}; i++ )); do
      printf '%s %s\n' "${recorded[${COV_LABELS[$i]}]:-$middle}" "$i"
    done | sort -k1,1nr -k2,2n
  )

  local load=() mine=() line at lightest s
  for (( s = 0; s < n; s++ )); do load[s]=0; done
  for line in "${order[@]}"; do
    seconds="${line%% *}"
    at="${line##* }"
    lightest=0
    for (( s = 1; s < n; s++ )); do
      if [ "${load[$s]}" -lt "${load[$lightest]}" ]; then lightest=$s; fi
    done
    load[lightest]=$(( load[lightest] + seconds ))
    if [ "$lightest" -eq $(( k - 1 )) ]; then mine[at]=1; fi
  done

  local labels=() fns=()
  for (( i = 0; i < ${#COV_LABELS[@]}; i++ )); do
    if [ -n "${mine[$i]:-}" ]; then
      labels+=("${COV_LABELS[$i]}")
      fns+=("${COV_FNS[$i]}")
    fi
  done
  COV_LABELS=("${labels[@]}")
  COV_FNS=("${fns[@]}")
}

COV_DIR=""
COV_RCS=()
COV_SECS=()

_cov_gate_worker() {
  local i="$1"
  local start=$SECONDS
  local rc=0
  export COVERAGE_FILE="$COV_DIR/data.$i"
  if [ -n "${COV_LIVE:-}" ]; then
    printf '\n>> running %s\n' "${COV_LABELS[$i]}"
    "${COV_FNS[$i]}" 2>&1 | tee "$COV_DIR/$i.out"
    rc="${PIPESTATUS[0]}"
  else
    "${COV_FNS[$i]}" > "$COV_DIR/$i.out" 2>&1 || rc=$?
  fi
  printf '%d %d\n' "$rc" "$((SECONDS - start))" > "$COV_DIR/$i.meta"
}

cov_at_once() {
  local gates="$(( $(sift_ci_jobs) / COV_INNER ))"
  [ "$gates" -lt 1 ] && gates=1
  printf '%s\n' "$gates"
}

run_cov_gates() {
  local jobs n i rc secs
  jobs="$(cov_at_once)"
  n="${#COV_FNS[@]}"
  COV_DIR="$(mktemp -d)"
  COV_RCS=()
  COV_SECS=()
  local parts_given="${COV_PARTS:-}"
  export COV_PARTS="${COV_PARTS:-$COV_DIR/parts}"

  for (( i = 0; i < n; i++ )); do
    while [ "$(jobs -rp | wc -l)" -ge "$jobs" ]; do wait -n; done
    _cov_gate_worker "$i" &
  done
  wait

  for (( i = 0; i < n; i++ )); do
    rc=1
    secs=0
    if [ -f "$COV_DIR/$i.meta" ]; then
      read -r rc secs < "$COV_DIR/$i.meta"
    else
      printf 'the gate did not report a result\n' > "$COV_DIR/$i.out"
    fi
    COV_RCS+=("$rc")
    COV_SECS+=("$secs")
  done
  cov_wholes_here "$parts_given"
  [ -z "$parts_given" ] && unset COV_PARTS
  return 0
}

cov_wholes_here() {  # cov_wholes_here <the COV_PARTS the caller gave, or nothing>
  local given="$1" one name count i last here rc
  for one in "${COV_PART_GATES[@]}"; do
    name="${one% *}"
    count="${one#* }"
    last=""
    here=0
    for (( i = 0; i < ${#COV_FNS[@]}; i++ )); do
      if [[ "${COV_FNS[$i]}" =~ ^_cov_${name}_[0-9]+$ ]]; then
        last=$i
        here=$(( here + 1 ))
      fi
    done
    [ -z "$last" ] && continue
    rc=0
    if [ "$here" -eq "$count" ]; then
      cov_whole "$name" "$COV_PARTS" >> "$COV_DIR/$last.out" 2>&1 || rc=$?
    elif [ -z "$given" ]; then
      printf 'only %s of the %s parts of the %s gate ran here and COV_PARTS names nowhere to keep them, so its 100%% is taken nowhere\n' \
        "$here" "$count" "$name" >> "$COV_DIR/$last.out"
      rc=1
    fi
    if [ "$rc" -ne 0 ] && [ "${COV_RCS[$last]}" = "0" ]; then COV_RCS[last]=$rc; fi
  done
}

cov_write_times() {  # cov_write_times <file>: each gate's seconds, a tab, its label
  local i
  mkdir -p "$(dirname "$1")"
  for (( i = 0; i < ${#COV_LABELS[@]}; i++ )); do
    printf '%s\t%s\n' "${COV_SECS[$i]}" "${COV_LABELS[$i]}"
  done > "$1"
}

cov_gates_cleanup() {
  [ -n "$COV_DIR" ] && [ -d "$COV_DIR" ] && rm -rf "$COV_DIR"
  COV_DIR=""
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  set -uo pipefail
  # quirk: cd with an empty string does nothing and returns zero
  cd "$(git rev-parse --show-toplevel)" || exit 1

  sift_ci_take_env

  if [ "${1:-}" = "--jobs" ]; then
    sift_ci_jobs
    exit 0
  fi

  if [ "${1:-}" = "--paths" ]; then
    cov_test_paths
    exit
  fi

  if [ "${1:-}" = "--gates" ]; then
    cov_dealt "${2:-}"
    exit
  fi

  if [ "${1:-}" = "--whole" ]; then
    [ -d "${2:-}" ] || { echo "coverage_gates.sh: --whole wants the folder the parts were kept in" >&2; exit 2; }
    failed=0
    for one in "${COV_PART_GATES[@]}"; do
      printf '>> coverage: the %s gate, its %s parts together\n' "${one% *}" "${one#* }"
      cov_whole "${one% *}" "$2" || failed=$(( failed + 1 ))
    done
    exit "$failed"
  fi

  if [ "${1:-}" = "--shard" ]; then
    shard="${2:-}"
    cov_take_shard "${shard%%/*}" "${shard#*/}" || exit 2
    shift 2
  fi
  if [ "${1:-}" = "--list" ]; then
    printf '%s\n' "${COV_LABELS[@]}"
    exit 0
  fi

  _find_uv || exit 2

  if [ -t 1 ]; then
    BOLD=$'\033[1m'; RED=$'\033[31m'; GREEN=$'\033[32m'; DIM=$'\033[2m'; RESET=$'\033[0m'
  else
    BOLD=""; RED=""; GREEN=""; DIM=""; RESET=""
  fi

  printf '%b>> coverage gates: %d gates, %s at a time, %s processes each%b\n' \
    "$BOLD" "${#COV_FNS[@]}" "$(cov_at_once)" "$COV_INNER" "$RESET"
  COV_LIVE=""
  [ "$(cov_at_once)" -eq 1 ] && COV_LIVE=1
  run_cov_gates

  failed=()
  for (( idx = 0; idx < ${#COV_LABELS[@]}; idx++ )); do
    printf '\n%b>> %s%b\n' "$BOLD" "${COV_LABELS[$idx]}" "$RESET"
    cat "$COV_DIR/$idx.out"
    if [ "${COV_RCS[$idx]}" = "0" ]; then
      printf '%bPASS%b  %s  %b(%ds)%b\n' \
        "$GREEN" "$RESET" "${COV_LABELS[$idx]}" "$DIM" "${COV_SECS[$idx]}" "$RESET"
    else
      failed+=("${COV_LABELS[$idx]}")
      [ -n "${COV_FAILED_FILE:-}" ] && cp "$COV_DIR/$idx.out" "$COV_FAILED_FILE.${COV_LABELS[$idx]//[^A-Za-z0-9_-]/-}.txt"
      printf '%bFAIL%b  %s  %b(exit %d, %ds)%b\n' \
        "$RED" "$RESET" "${COV_LABELS[$idx]}" "$DIM" "${COV_RCS[$idx]}" "${COV_SECS[$idx]}" "$RESET"
    fi
  done
  [ -n "${COV_TIMES_FILE:-}" ] && cov_write_times "$COV_TIMES_FILE"
  [ -n "${COV_FAILED_FILE:-}" ] && printf '%s\n' "${failed[@]}" | sed '/^$/d' > "$COV_FAILED_FILE"
  cov_gates_cleanup

  if [ "${#failed[@]}" -gt 0 ]; then
    printf '\n%bfailed gates:%b\n' "$RED" "$RESET"
    for f in "${failed[@]}"; do printf '  %s%s%s\n' "$RED" "$f" "$RESET"; done
    exit "${#failed[@]}"
  fi
  printf '\n%ball %d coverage gates passed%b\n' "$GREEN" "${#COV_LABELS[@]}" "$RESET"
  exit 0
fi
