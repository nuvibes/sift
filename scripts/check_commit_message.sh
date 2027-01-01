#!/usr/bin/env bash

set -uo pipefail

MSG_FILE="${1:?usage: check_commit_message.sh <message file>}"

FAIL=0
note() { printf '  \033[31mFAIL\033[0m %s\n' "$*" >&2; FAIL=1; }

READ_WHOLE=
# shellcheck disable=SC2329  # called by the trap
stopped() {
  if [ -z "$READ_WHOLE" ] && [ "$FAIL" -eq 0 ]; then
    note "the check stopped before it had read the whole message; commit again"
  fi
}
trap stopped EXIT

if [ ! -r "$MSG_FILE" ]; then
  note "the message file $MSG_FILE cannot be read"
  exit 1
fi

# quirk: git drops a message's lines that start with #, and all below the scissors line that git commit -v writes
body=$(sed '/^# -\{24\} >8 -\{24\}$/,$d' "$MSG_FILE" | grep -v '^#' || true)

if ! top=$(git rev-parse --show-toplevel) || ! cd "$top"; then
  note "git could not say where this tree is, so the message was not read; commit again"
  exit 1
fi

# quirk: grep -P needs a UTF-8 locale, and the shell that git starts a hook in has none
export LC_ALL=C.UTF-8

if ! printf 'a\xc3\xa9b' | grep -qP '[^\x00-\x7F]'; then
  note "grep cannot run -P here, so the checks below would pass ANY message"
  exit 1
fi

subject=$(printf '%s\n' "$body" | sed '/^[[:space:]]*$/d' | head -1)

if [ -z "$subject" ]; then
  READ_WHOLE=1
  exit 0  # an empty message aborts the commit on its own
fi

if [ "${#subject}" -gt 72 ]; then
  note "the subject is ${#subject} characters; 72 is the most"
fi

under=$(printf '%s\n' "$body" | sed '/./,$!d' | sed -n 2p)
if [ -n "${under//[[:space:]]/}" ]; then
  note "the line under the subject is not blank, so git reads it as part of the subject"
fi

TYPES='feat fix chore docs test refactor perf build ci'
if ! printf '%s\n' "$subject" | grep -qP "^(?:${TYPES// /|})(?:\([a-z0-9][a-z0-9-]*\))?: \S"; then
  note "the subject is not type(area): the change, with the type one of: $TYPES (the area in lower case, and optional)"
fi

if printf '%s\n' "$body" | grep -qP '[^\x00-\x7F]'; then
  note "the message holds a character outside ASCII:"
  printf '%s\n' "$body" | grep -nP '[^\x00-\x7F]' | sed 's/^/      /' >&2
fi

LIST=tests/gates/data/narration.json
if [ ! -r "$LIST" ]; then
  note "$LIST is missing, so the message cannot be read against it"
else
  # quirk: bash's read with a tab for IFS folds an empty field into the separator beside it
  entries=$(sed -n 's/^[[:space:]]*{"pattern": "\([^"]*\)"\(, "case": true\)\{0,1\}, "example": "\([^"]*\)", "clean": "[^"]*"},\{0,1\}$/i\2\t\1\t\3/p' "$LIST" \
    | sed 's/\\\\/\\/g')
  expected=$(grep -c '"pattern":' "$LIST")
  read_back=$(printf '%s\n' "$entries" | sed '/^$/d' | wc -l)
  if [ "$read_back" -ne "$expected" ]; then
    note "read $read_back of the $expected entries in $LIST; its layout has changed under this reader"
  fi
  said=""
  while IFS=$'\t' read -r sensitive pattern example; do
    [ -z "$pattern" ] && continue
    flags=-iP
    [ "$sensitive" != i ] && flags=-P
    if ! printf '%s\n' "$example" | grep -q "$flags" -- "$pattern"; then
      note "the entry [$pattern] does not match its own example here, so it would pass anything"
      continue
    fi
    hit=$(printf '%s\n' "$body" | grep -o "$flags" -- "$pattern" | head -1)
    [ -n "$hit" ] && said+="[$hit] "
  done <<< "$entries"
  if [ -n "$said" ]; then
    note "narrates rather than describes the change: $said"
  fi
fi

READ_WHOLE=1
if [ "$FAIL" -ne 0 ]; then
  cat >&2 <<'EOF_HELP'

  A subject of 72 characters or fewer shaped type(area): the change, such as
  fix(theater): shuffle keeps the current clip; a body of plain factual lines if it needs one.

EOF_HELP
  exit 1
fi
exit 0
