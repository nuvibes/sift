<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="frontend/static/brand/lockup-dark.svg">
    <img src="frontend/static/brand/lockup-light.svg" alt="Sift" height="96">
  </picture>
  <br>
  <img src="docs-site/src/assets/screens/library-browse.jpg" alt="Sift's Browse screen, a grid of pictures and clips beside the sidebar." width="100%">
</h1>

<p align="center">
  <a href="https://github.com/nuvibes/sift/actions/workflows/quick.yml"><img src="https://github.com/nuvibes/sift/actions/workflows/quick.yml/badge.svg?branch=main" alt="quick"></a>
  <a href="https://github.com/nuvibes/sift/actions/workflows/codeql.yml"><img src="https://github.com/nuvibes/sift/actions/workflows/codeql.yml/badge.svg?branch=main" alt="CodeQL"></a>
  <a href="https://github.com/nuvibes/sift/releases/latest"><img src="https://img.shields.io/github/v/release/nuvibes/sift?label=release" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue" alt="License: AGPL-3.0"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Fnuvibes%2Fsift%2Fmain%2Fpyproject.toml&amp;label=python" alt="Python"></a>
  <a href="https://github.com/nuvibes/sift/releases/latest"><img src="https://img.shields.io/badge/Windows-x64-blue" alt="Windows x64"></a>
  <a href="SECURITY.md#verifying-a-release"><img src="https://img.shields.io/badge/releases%20signed-minisign-blue" alt="Releases signed: minisign"></a>
  <a href="https://nuvibes.github.io/sift/"><img src="https://img.shields.io/badge/docs-read-blue" alt="Docs"></a>
  <a href="https://discord.gg/VjHQDA3kSw"><img src="https://img.shields.io/badge/discord-join-5865F2?logo=discord&amp;logoColor=white" alt="Discord"></a>
</p>

Sift is a media manager for your photo and video folders. You can browse, download, watch and
organize them in one place. It recognizes faces, reads watermarks and looks up details, so a
collection with no structure gets some. Theater plays up to four videos side by side. Sift is in
early development.

> **Note:** Sift changes a file only when you confirm, but keep a backup of your media. A Sift
> backup holds Sift's records, never your files.

## What Sift does

- **Indexes your folders where they are.** A scan reads your files and keeps thumbnails and previews
  apart from them. Sift moves, renames or deletes a file only after you confirm.
- **Downloads from a link.** Sift runs yt-dlp and gallery-dl for you, and can send a Site's
  downloads through a WireGuard tunnel.
- **Recognizes the people in your files.** Faces runs the InsightFace models, or a pair with a
  permissive license, on the computer running Sift.
- **Searches by what a picture shows.** Smart Search finds files from a few words you type, with
  SigLIP 2.
- **Reads a Site's watermark.** Watermarks reads the address burned into a picture with PP-OCRv4 and
  adds the file to that Site.
- **Names songs.** Music compares the sound of your files with Chromaprint, and names a song with
  AcoustID when you turn that on.
- **Fills in details from stash-boxes.** Sift looks up your files on StashDB, FansDB and PMVStash
  when you add a box and turn on lookups.
- **Shares only what you choose.** Each User sees what you share with them, and Hidden keeps files
  out of sight until you unlock it.

Sift downloads no model until you turn on the feature that needs it.
[docs/model-licences.md](docs/model-licences.md) lists each model's license and its training
data.

## Install

Sift is a desktop app for 64-bit Windows. Download the installer, the file ending in
`-x64-setup.exe`, from the [latest release](https://github.com/nuvibes/sift/releases/latest). It
installs for the person signed in to Windows and needs no administrator rights. For the steps, see
[Step 1: Install Sift](https://nuvibes.github.io/sift/get-started/install-sift/).

Every release carries a signature. [SECURITY.md](SECURITY.md#verifying-a-release) shows how to check a
download, and Sift checks every update the same way before it installs it.

## Documentation

[Sift's documentation](https://nuvibes.github.io/sift/) covers installing Sift, each screen of your
library and every setting. Ask a question or report a bug in
[this repository's issues](https://github.com/nuvibes/sift/issues), or talk with other people who use
Sift on [Sift's Discord](https://discord.gg/VjHQDA3kSw).

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) covers building Sift from source, the checks every change runs
and how to write a commit. [ARCHITECTURE.md](ARCHITECTURE.md) describes how the code fits together.

## Security

Report a vulnerability privately, never as a public issue. [SECURITY.md](SECURITY.md) explains how
to report one and what Sift protects.

## License

Sift's license is AGPL-3.0-or-later (see [LICENSE](LICENSE)). [NOTICE](NOTICE) lists the tools
the installer carries and their licenses.
