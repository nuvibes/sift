---
title: 'Step 1: Install Sift'
description: Download and install Sift on Windows.
sidebar:
  order: 1
---

Sift is a desktop app for 64-bit Windows. To install it, download the file ending in `-x64-setup.exe` from the [latest release](https://github.com/nuvibes/sift/releases/latest) on GitHub.

## Run the installer

1. Open the installer you downloaded.
2. If Windows shows **Windows protected your PC**, click **More info**, then click **Run anyway**.
3. On **Where to install Sift**, keep the default folder or choose another one, then click **Install**.
4. When **Sift is installed** appears, click **Next**, keep **Open Sift now** selected, and click **Finish**.

Sift opens and asks you a few setup questions. Continue to [Step 2: Your first start](/get-started/your-first-start/#_top).

## Why Windows warns you

Windows SmartScreen warns you about apps it doesn't recognize. Sift's installer doesn't have a paid code signing certificate, so Windows can't identify its publisher. Sift has its own signature instead, and verifies every update before installing it. To verify a download yourself, see [Verifying a release](https://github.com/nuvibes/sift/blob/main/SECURITY.md#verifying-a-release).

## Where Sift keeps its files

Sift installs for the current Windows user only, so it doesn't need administrator rights. The app is in `%LOCALAPPDATA%\Programs\Sift`. Sift's data is in `%LOCALAPPDATA%\Sift`, unless you choose another folder during setup.

Sift doesn't move your photos and videos. Thumbnails and previews are in Sift's data folder, separate from your media. Uninstalling Sift doesn't delete your library unless you select **Also delete Sift's data (the database and settings)** in the uninstaller.

## Updates

Sift checks for updates every few hours and notifies you when a new version is available. To turn this off, or to check immediately with **Check now**, open [Settings > Updates and Info > Check for new versions automatically](/settings/updates#updates.check_for_new_versions).

Sift never installs an update without asking you. When you install one, Sift verifies the download first. Updating doesn't change your library.
