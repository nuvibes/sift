---
title: Downloads
description: Download files by pasting a link, and manage your download queue.
---

Paste a link to download its files and add them to your library. To open Downloads, click [Downloads](/downloads) in the sidebar.

![Downloads, with the paste box and an empty queue](../../../assets/screens/library-downloads.jpg)

Sift downloads files using yt-dlp and gallery-dl, two open-source download tools. Sift automatically files each download under the Username that posted it. To see every Site you can download from, click **Open supported Sites**.

## Download a link

Paste a link into **Paste a link**, or anywhere on the page, and click **Download**. You can paste several links at the same time.

If you paste a link to a creator's page, Sift shows how many files it has. Choose **Download all** or **Download only this link** to start.

## The queue

Use the tabs to see downloads by status. **Needs you** shows downloads that need you to do something, such as adding cookies or fixing a failed download. **Sort by** also has **Site A-Z**. Click **Show more** to see a download's details, and **Copy the details** to copy them for a bug report.

**Pause the queue** pauses every download that hasn't started yet. Downloads already in progress will finish. To pause one download, choose **Pause** in its menu. **Resume** continues from where it stopped.

## What a download's menu does

Right-click a download, or click its three dots, to open its menu. The options depend on the download's status. These need more explanation:

- **Move to the front**: start this download next.
- **Cancel**: stop the download and delete the part that already downloaded.
- **Open quarantine**: open [`Organize > Quarantined and skipped files`](/organize/quarantine) to review a quarantined download.
- **Download anyway**: download a file that Sift skipped.
- **Remove from the list**: remove the download from this list. The file stays in your library.

**Already in library** means you already have the file.

## Options

The **Options** menu has **Edit cookies**, **Open settings** and **Skip links you already downloaded**. Use **Download folder** to choose the folder for your next downloads. Admins can also use **Start or join a Swap**.

## Cookies

Some Sites only show their files when you sign in. To download from them, add your browser's cookies for that Site. Choose **Options > Edit cookies**, or open [Settings > Sites and Tunnels > Cookies](/settings/sites#sites.cookies). Downloads that need cookies wait in **Needs you** until you add them.

## Where files go

Sift saves downloads to the folder in [Settings > Downloads > Download folder](/settings/downloads#downloads.default_folder). To use a different folder for your next downloads, choose one in **Options > Download folder**. If the folder is outside your library, Sift adds it to your library.

Use [Settings > Downloads > Filename template](/settings/downloads#downloads.name_template) to choose how Sift names downloaded files and which subfolder they go in.

The **Connection** line under the paste box shows which Sites use a tunnel. Click **Edit** to change this in [Settings > Sites and Tunnels > Site tunnels](/settings/sites#sites.routing).
