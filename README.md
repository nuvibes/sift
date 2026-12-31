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
organize your media in one app. Sift organizes your library using facial recognition, watermark
recognition and details from stash-boxes. Theater plays up to four videos side by side. Sift is in
early development.

> **Note:** Sift only changes a file when you confirm it, but you should still back up your media. A
> Sift backup includes Sift's database, not your photos and videos.

## What Sift does

- **Your existing folders.** Sift scans your folders and stores thumbnails and previews separately.
  Sift only moves, renames or deletes a file after you confirm it.
- **Downloads.** Paste a link to download it with yt-dlp or gallery-dl. You can send a Site's
  downloads through a WireGuard tunnel.
- **Facial recognition.** Find the people in your files using the InsightFace models, or a pair of
  models with a permissive license. Both run on the computer running Sift.
- **Smart Search.** Find files using natural language descriptions. Smart Search uses the SigLIP 2
  model.
- **Watermark recognition.** Find out which Site a file came from by its watermark, using PP-OCRv4.
- **Music recognition.** Match Songs to your files using Chromaprint, and name them using AcoustID
  if you turn it on.
- **Stash-boxes.** Fill in details about your files from StashDB, FansDB and PMVStash.
- **Sharing and Hidden.** Choose what each User can see, and hide files behind a PIN.

Sift doesn't download a model until you turn on the feature that uses it.
[docs/model-licences.md](docs/model-licences.md) lists the license and training data of each model.

## Install

Sift is a desktop app for 64-bit Windows. Download the installer, the file ending in
`-x64-setup.exe`, from the [latest release](https://github.com/nuvibes/sift/releases/latest). Sift
installs for the current Windows user and doesn't need administrator rights. For step-by-step
instructions, see [Step 1: Install Sift](https://nuvibes.github.io/sift/get-started/install-sift/).

Every release has a signature. [SECURITY.md](SECURITY.md#verifying-a-release) explains how to verify
a download. Sift verifies every update the same way before installing it.

## Documentation

[Sift's documentation](https://nuvibes.github.io/sift/) covers installation, every screen and every
setting. Ask a question or report a bug in
[Sift's issues](https://github.com/nuvibes/sift/issues), or join
[Sift's Discord](https://discord.gg/VjHQDA3kSw).

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) explains how to build Sift from source, which checks every change
runs and how to write a commit. [ARCHITECTURE.md](ARCHITECTURE.md) explains how the code fits together.

## Security

Report a vulnerability privately, never as a public issue. [SECURITY.md](SECURITY.md) explains how to
report one and what Sift protects against.

## License

Sift's license is AGPL-3.0-or-later (see [LICENSE](LICENSE)). [NOTICE](NOTICE) lists the tools
the installer carries and their licenses.
