# Contributing to Sift

Thanks for your interest in Sift. This page explains how to build Sift, which checks every change
runs, and how to write the code, the text on screen and the commit. Sift has one maintainer, and a
change that follows this page is quicker to review.

## Before you start

- **A bug**: open an issue with the steps to reproduce it. Never report a security problem in a public
  issue. [SECURITY.md](SECURITY.md) explains how to report it privately.
- **A feature, or anything larger than a fix**: open an issue first and explain what you want to
  change and why. A pull request without an issue may not fit the plans for Sift.
- **The code**: [ARCHITECTURE.md](ARCHITECTURE.md) explains how the code fits together and which
  check enforces each rule.

## Build and run Sift

You need Python 3.13, [uv](https://docs.astral.sh/uv/) and Node.js 22 (the exact version is in
`.nvmrc`). The installer includes Python 3.13, which is the first version with the pre-shared-key TLS
that two devices use for a Swap. From a clone of the repository:

```sh
uv sync --frozen --extra dev                 # the exact versions in uv.lock, with the checks
uv run pre-commit install --install-hooks    # the commit, commit-message and pre-push hooks
(cd frontend && npm ci && npm run build)     # the browser client, built into src/sift/web
uv run sift                                  # the server, on http://127.0.0.1:5171
```

On Windows, `uv run python scripts/fetch_vendor.py` downloads ffmpeg, the libwebp tools, yt-dlp,
gallery-dl and QuickJS, and verifies each one using a pinned SHA-256. It also verifies the tunnel
client and the HEIF reader's wheel, which this repository builds itself. Use `--build-missing` to build
one you don't have. Also add `--wheel-by-contents`, unless you're on the computer that builds Sift's
releases. A wheel you build yourself doesn't match the release's digest, so the script checks the
libraries inside it instead. On other operating systems, Sift uses the copies on your
`PATH`. The desktop app is in `desktop/`, with its own README, and `scripts/release.py` builds the
installer.

### SQLite

Sift uses the version of SQLite that comes with your Python, and checks its options at startup.

- Sift needs **FTS5** for every search. Without it, Sift stops at startup and logs the
  reason.
- **Extension loading** is optional. If it isn't available, Sift adds a line to the startup log.

The startup log shows both along with the version, and so does `/health` for admins. The database runs
in WAL mode. If you can, use a version of SQLite with the fix for the WAL checkpoint race (3.51.3,
3.50.7 or 3.44.6).

### Dependencies

`uv.lock` pins every Python dependency, and CI installs from it. Add a dependency to
`pyproject.toml`, then run `uv lock`.

```sh
uv run pip-audit            # known vulnerabilities in the locked versions
./scripts/sbom.sh           # writes sbom.cdx.json (CycloneDX)
```

The tools the installer includes aren't Python packages. [NOTICE](NOTICE) lists them with their
licenses.

### The documentation

Astro and Starlight build [Sift's documentation](https://nuvibes.github.io/sift/) from
`docs-site/`. `scripts/docs_generate.py` writes the pages that describe something declared elsewhere:
each Settings page from the settings Sift registers, around an opening written by hand in
`docs-site/openings/settings/`; What's new from `CHANGELOG.md`; and the API reference from
`frontend/openapi.json`. A person writes every other page by hand in `docs-site/src/content/docs/`.

```sh
(cd docs-site && npm ci && npm run build && npm run preview)   # the site, on http://localhost:4321/sift/
uv run python scripts/docs_generate.py                         # write the generated pages again
uv run python scripts/check_docs.py                            # the docs checks
```

The docs checks need [Vale](https://vale.sh/) 3.24.0, on your `PATH` or named in `DOCS_VALE`. The
commit hook runs them whenever a change touches the docs, the server or the client's settings.

## The checks

Hooks run on every commit, and some of them run again before every push. To check the whole tree
yourself, use `./scripts/ci-local.sh` (see below).

- **At every commit**: `gitleaks` on the changed files, `shellcheck`, the repository
  hygiene rules, the dash rule, the code-shape ratchet, `semgrep` with Sift's own rules, `ruff`
  (lint and format), `prettier` on the browser client, the client's structural gates, and the
  entries the repository root may hold. The dash rule, the code-shape ratchet and `semgrep` read only
  the files in the commit, or the whole tree when the commit changes the check itself.
- **At the commit message**, the subject's shape and the narration list (see below).
- **Before every push**: `gitleaks` over the whole history, the repository hygiene rules, and the
  dash rule, the code-shape ratchet and `semgrep` over the whole tree.
- **In CI on every push**: all of the above, `mypy --strict` as Windows reads the code, the client's
  types and unit tests, the client's types against the server's description of its routes, the
  dependency audits, and the repository's gates in `tests/gates/`.

`./scripts/ci-local.sh` runs the quick checks the way CI does, and `./scripts/ci-local.sh --all`
runs everything, coverage included.

Every rule in `tests/gates/` and `semgrep/` has a test that plants the mistake and expects the rule
to catch it, which proves the rule can fail. If you add a rule, add a test like this with it.

### The tests

The server's whole suite takes more than an hour. While you work, only run the tests for the code you
changed:

```sh
uv run pytest -p no:cacheprovider src/sift/slices/tags_ratings/tests   # one part of the server
cd frontend && npm run test:unit                                       # the browser client
cd frontend && npm run test:e2e                                        # the browser suite (slowest)
```

The browser client's tests only run on the Node.js version in `.nvmrc`, the same as the hosted checks.
Use `UNIT_ANY_NODE=1` to run them on another version. The result may be different from the hosted one.

## Writing the code

- **A comment says why the code is as it is**, in a short paragraph at most. What the code does is
  the code's job. Measurements, the story of a change and the alternatives turned down go in the
  commit message and the pull request, never in the tree. No dates, and no references to anything
  outside this repository. `tests/gates/data/narration.json` lists the words the checks refuse.
- **A docstring states what a thing is for**, and the reason behind it when that isn't obvious.
- **A ratchet holds both.** `scripts/check_code_shape.py` (the server) and
  `frontend/scripts/check_code_shape.js` (the browser client and the desktop app) record every file
  whose comments are more than a quarter of its lines, every module over 800 lines of code (blank
  lines, comments and docstrings are not counted, so they cost a full file no room), every Python
  function over 80 lines and every test file over 2,000. They also record every function whose
  cyclomatic complexity is over 10 in Python (counted as ruff's C901 counts it) or over 20 in
  TypeScript (branches, loops, catches, cases and short-circuits, each function by itself). A
  recorded number may only fall, and the hooks record a fall for you.
- **The source is ASCII,** and two hyphens are never a dash, in code, comments or copy. Text on
  screen writes a real em dash as `\u2014`.
- **Every Python file starts with** `# SPDX-License-Identifier: AGPL-3.0-or-later`.

## Writing the words on screen

- **Write the way the examples do.** `tests/gates/data/copy_pairs.json` shows sentences
  before and after a rewrite. Read it before you write or change any text.
- **Use Sift's words.** `tests/gates/data/vocabulary.json` lists the name of each thing (Site, Username,
  Person, User, Cookies, Song, Swap, Tag, Loop, stash-box, Hidden), the words they replaced, and the
  verbs a button can start with. A check reads all of the text on screen. Search the client for a word
  before you name something.
- **Sentence case, American spelling and contractions**, with at most 40 words in a sentence
  and usually far fewer. A name always keeps its capital (Site, Photo Set, Tasks and Activity).
- **Name a screen or setting by its breadcrumb**, the path the settings search takes pasted. On
  screen a setting is a `SettingLink`, which opens Settings at that row. In the documentation site
  the path links to the row on its page:
  `[Settings > Tasks and Activity > Logs](/settings/tasks#activity.log)`. In this repository's own
  documents it stands in code ticks: `Settings > Tasks and Activity > Logs`.
- **Invent the names in tests and examples.** Use the people, Sites and usernames in
  `tests/gates/data/names_cast.txt`, or add a new invented one there. Never a real person, username,
  media id, address or path from your own computer.
- **A change to a screen, a setting or a menu comes with its docs change**, on the page of Sift's
  documentation that describes it.

## Commits and pull requests

- **The subject is `type(area): the change`**, at most 72 characters, such as
  `fix(theater): shuffle keeps the current clip`. It uses a fixed list of types: `feat`, `fix`,
  `chore`, `docs`, `test`, `refactor`, `perf`, `build` and `ci`. The area is one lower-case word,
  hyphenated when it needs more, and absent when a change has none: `build: Sift 0.2.1`. A
  body, where a change needs one, is plain lines of fact. The commit-message hook checks all of it.

- **Each pull request has one change, with its tests.** If it changes what's on screen, explain what to
  click to see it.

## Contributions written with a language model

You can use a language model to write a change, but review it before you open a pull request. You need
to read and understand every line, run the checks, and be able to answer questions about it. The same
applies to issues and reviews.

## The HTTP API is internal

The routes under `/api` are for Sift's own browser client and desktop app. They aren't a public API,
and they can change in any release without notice. `frontend/openapi.json` describes them for the
client's types.

## License

Sift's license is AGPL-3.0-or-later, and you contribute under the same license.
