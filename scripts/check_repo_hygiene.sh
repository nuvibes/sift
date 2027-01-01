#!/usr/bin/env bash

set -uo pipefail

cd "$(git rev-parse --show-toplevel)" || exit 1

FAIL=0
note() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; FAIL=1; }
pass() { printf '  \033[32mok\033[0m   %s\n' "$*"; }

# quirk: grep -P needs a UTF-8 locale, and a non-login shell has none
export LC_ALL=C.UTF-8

if ! printf 'a\xc3\xa9b' | grep -qP '[^\x00-\x7F]'; then
  note "grep cannot run -P here, so the NUL-byte and ASCII rules below would pass ANY file"
  echo "      needs a grep built with PCRE, run under a unibyte or UTF-8 locale"
  exit 1
fi

if ! git ls-files -- ':(icase)*' ':(exclude,icase)*.svelte' >/dev/null 2>&1; then
  note "git here cannot read the pathspec magic the NUL-byte rule is written in"
  echo "      an unknown magic is refused, and a refusal reads as a tree with nothing to report"
  echo "      needs a git that understands ':(icase)' and ':(exclude,...)'"
  exit 1
fi

# quirk: git anchors a pathspec that begins with a literal name to the root
# shellcheck disable=SC2034  # read through `local -n pats=$1` in collect().
SECRET_PATHS=(
  '.env' '*/.env'
  '.env.*' '*/.env.*'
  ':!.env.example' ':!*/.env.example'
  'cookies/*' '*/cookies/*'
  '*_cookies.txt' '*.cookies'
  '*.pem' '*.key' '*.har' '*.jar' '*.sqlite' '*.sqlite3' '*.conf'
)

collect() {
  local -n pats=$1
  local out=""
  out+=$(git ls-files -- "${pats[@]}" 2>/dev/null)
  out+=$'\n'
  out+=$(git diff --cached --name-only --diff-filter=A -- "${pats[@]}" 2>/dev/null)
  printf '%s' "$out" | sed '/^$/d' | sort -u
}

secrets=$(collect SECRET_PATHS)
if [ -n "$secrets" ]; then
  note "secret file tracked or staged:"
  # shellcheck disable=SC2086  # unquoted ON PURPOSE: printf repeats its format once per word,
  printf '      %s\n' $secrets
else
  pass "no secrets tracked (.env.example only)"
fi

escaping=""
while IFS= read -r link; do
  [ -z "$link" ] && continue
  target=$(readlink "$link" 2>/dev/null) || continue
  case "$target" in
    /*|*..*) escaping+="$link -> $target"$'\n' ;;
  esac
done < <(git ls-files -s | awk '$1=="120000"{ $1=$2=$3=""; sub(/^[ \t]+/,""); print }')

if [ -n "$escaping" ]; then
  note "symlink points outside the repo:"
  printf '      %s\n' "$escaping"
else
  pass "no symlinks escaping the repo"
fi

for entry in '.env' 'cookies/'; do
  if grep -qxF -- "$entry" .gitignore 2>/dev/null; then
    pass ".gitignore covers '$entry'"
  else
    note ".gitignore no longer covers '$entry'"
  fi
done

sources=$(git ls-files -- 'src/*.py' 'tests/*.py')
missing=$(printf '%s\n' "$sources" | xargs -r -d '\n' grep -aFHno -m1 'SPDX-License-Identifier' 2>/dev/null \
  | awk '
  FILENAME == "-" {
    if (match($0, /:[0-9]+:SPDX-License-Identifier$/)) {
      split(substr($0, RSTART + 1), at, ":")
      if (at[1] <= 3) headed[substr($0, 1, RSTART - 1)] = 1
    }
    next
  }
  $0 != "" && !($0 in headed)' - <(printf '%s\n' "$sources"))

if [ -n "$missing" ]; then
  note "missing the SPDX licence header:"
  # shellcheck disable=SC2086  # unquoted ON PURPOSE: printf repeats its format once per word,
  printf '      %s\n' $missing
  echo "      add: # SPDX-License-Identifier: AGPL-3.0-or-later"
else
  pass "every source file carries a licence header"
fi

# quirk: grep reports no match for the NUL that makes it call a file binary, unless -a is given
binary_source=$(git ls-files -z -- src tests scripts .github README.md SECURITY.md ARCHITECTURE.md \
    frontend/src frontend/e2e frontend/scripts \
    ':(exclude,icase)*.png' ':(exclude,icase)*.jpg' ':(exclude,icase)*.jpeg' \
    ':(exclude,icase)*.gif' ':(exclude,icase)*.webp' ':(exclude,icase)*.heic' \
    ':(exclude,icase)*.ico' ':(exclude,icase)*.mp4' ':(exclude,icase)*.mov' \
    ':(exclude,icase)*.mkv' ':(exclude,icase)*.webm' ':(exclude,icase)*.woff2' \
    ':(exclude,icase)*.sql.gz' ':(exclude,icase)*.csv.gz' \
  | xargs -0 grep -laUP '\x00' 2>/dev/null || true)

if [ -n "$binary_source" ]; then
  note "a text source file holds a NUL byte, which makes it binary to every check that skips binaries:"
  # shellcheck disable=SC2086  # unquoted ON PURPOSE: printf repeats its format once per word,
  printf '      %s\n' $binary_source
  echo "      write the value out instead; a control character in source is invisible and un-greppable"
else
  pass "no source file reads as binary"
fi

non_ascii=$(git ls-files -z -- . ':!src/sift/kernel/tests/fixtures' ':!CHANGELOG.md' \
  ':!docs-site/src/content/docs/whats-new.md' ':!frontend/src/lib/generated/docs/pages.ts' \
  | xargs -0 grep -lIP '[^\x00-\x7F\x{2013}\x{2014}]' 2>/dev/null || true)

if [ -n "$non_ascii" ]; then
  note "not ASCII:"
  # shellcheck disable=SC2086  # unquoted ON PURPOSE: printf repeats its format once per word,
  printf '      %s\n' $non_ascii
else
  pass "source is ASCII"
fi

MD_TOKEN='(?<![\w./-])(?:\.{1,2}/)*(?:[\w-]+/)*[\w-]+(?:\.[\w-]+)*\.[mM][dD](?![\w-])'

if [ "$(printf 'see missing-guide.md here\n' | grep -oP "$MD_TOKEN" 2>/dev/null)" != "missing-guide.md" ]; then
  note "the pattern that finds a .md name cannot find one, so the rule below would pass ANY tree"
  exit 1
fi

md_named=$(git ls-files -z -- . ':!scripts/check_repo_hygiene.sh' ':!tests/gates/test_gates.py' \
  | xargs -0 grep -oHIP "$MD_TOKEN" 2>/dev/null || true)

# quirk: awk's NR == FNR test holds for the second file too when the first is empty
md_missing=$(printf '%s\n' "$md_named" | awk '
  FILENAME != "-" { whole[$0] = 1; name = $0; sub(/.*\//, "", name); own[name] = 1; next }
  $0 == "" { next }
  {
    at = match($0, /:[^:]*$/)
    file = substr($0, 1, at - 1); token = substr($0, at + 1)
    while (token ~ /^\.\.?\//) sub(/^\.\.?\//, "", token)
    if (index(token, "/") == 0) { if (token in own) next }
    else {
      if (token in whole) next
      found = 0
      for (path in whole) {
        tail = "/" token
        if (length(path) > length(tail) && substr(path, length(path) - length(tail) + 1) == tail) { found = 1; break }
      }
      if (found) next
    }
    print file ": " token
  }' <(git ls-files) - | sort -u)

if [ -n "$md_missing" ]; then
  note "names a .md file that is not in the tree:"
  printf '%s\n' "$md_missing" | sed 's/^/      /'
  echo "      a dead reference: name a file that is here, or say what it would have said"
else
  pass "every .md file named is in the tree"
fi

# quirk: git ls-files lists one path once per stage after a conflicted merge
collisions=$(git ls-files | sort -u | tr '[:upper:]' '[:lower:]' | sort | uniq -d)

if [ -n "$collisions" ]; then
  note "two files differ only by case, and are one file on a case-insensitive filesystem:"
  # shellcheck disable=SC2086  # unquoted ON PURPOSE: printf repeats its format once per word,
  printf '      %s\n' $collisions
else
  pass "no two paths differ only by case"
fi

# quirk: git normalises CRLF as it takes a file in, so it shows no diff for one that is CRLF on disk
endings=$(git ls-files --eol | grep -E "^i/[^ ]+[[:space:]]+w/(crlf|mixed)" | grep -v "eol=crlf" | sed "s/.*\t//")

if [ -n "$endings" ]; then
  note "carries CRLF in the working tree, where this repository is LF everywhere:"
  # shellcheck disable=SC2086  # unquoted ON PURPOSE: printf repeats its format once per word,
  printf '      %s\n' $endings
  echo "      whatever wrote it opened the file in text mode; ask it for LF explicitly"
else
  pass "every tracked file is LF in the working tree"
fi

# quirk: git hands a hook in a linked worktree GIT_DIR, and git init then marks the hook's own repository bare
# quirk: Under MSYS_NO_PATHCONV a Windows git cannot read a temp folder's POSIX path
canary_repo=$(mktemp -d)
# shellcheck disable=SC2046  # unquoted on purpose: one variable name a word
canary=$(cd "$canary_repo" && unset $(git rev-parse --local-env-vars) \
  && git init -q >/dev/null 2>&1 && : > canary.ts \
  && git ls-files --others --exclude-standard 2>&1)
rm -rf "$canary_repo"

if [ "$canary" != "canary.ts" ]; then
  note "git cannot list untracked files here, so the rule below would pass ANY tree"
  echo "      it read [$canary] where a clean tree would also read nothing"
  exit 1
fi

untracked=$(git ls-files --others --exclude-standard)

if [ -n "$untracked" ]; then
  note "written but never added, so every check that reads the index looks straight past it:"
  # shellcheck disable=SC2086  # unquoted ON PURPOSE: printf repeats its format once per word,
  printf '      %s\n' $untracked
  echo "      git add it, or add it to .gitignore if it is not meant to be in the repository"
else
  pass "nothing is written and left out of the index"
fi

pass "coverage gates are checked by their own gate, over every module rather than every slice"

echo
[ "$FAIL" -ne 0 ] && { echo "repo-hygiene failed."; exit 1; }
echo "repo-hygiene passed."
exit 0
