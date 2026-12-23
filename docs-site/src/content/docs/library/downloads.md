---
title: Downloads
description: Paste a link and Sift downloads the file into your library, with the queue, its states and where files go.
---

Downloads takes a link you paste, downloads the files the link points to, and adds them to your library. To open it, click [Downloads](/downloads) in the sidebar.

![Downloads, with the paste box and an empty queue](../../../assets/screens/library-downloads.jpg)

Sift downloads with yt-dlp and gallery-dl, two open-source downloaders that read each Site's pages. Sift finds who posted a file and adds the file to their Username. To see every Site Sift can download from, click **Open supported Sites**.

## Download a link

Paste a link into **Paste a link**, or anywhere on the screen, and click **Download**. Paste several links together to queue them all.

When a link is a creator's whole page, Sift first shows how many files it found, with **Download all** and **Download only this link**. Nothing is queued until you choose.

## The queue

The tabs over the list split the queue, and **Sort by** adds **Site A-Z** to the usual orders. **Needs you** holds the downloads that stopped for something only you can fix, such as missing cookies or a failure. Click **Show more** on a row to open its details, and **Copy the details** to copy them for a bug report.

**Pause the queue** holds back every download that hasn't started, and anything already downloading finishes. To hold back one download, choose **Pause** from its menu. What it downloaded so far is kept, and **Resume** continues from there.

## What a download's menu does

Right-click a row, or click its three dots, to open its menu. It offers only the rows that fit the download's state. These need a word:

- **Move to the front**: on a queued download, starts it next.
- **Cancel**: stops a download and drops what it downloaded so far.
- **Open quarantine**: on a quarantined download, opens [`Organize > Quarantined and skipped files`](/organize/quarantine).
- **Download anyway**: on a download Sift skipped, downloads it after all.
- **Remove from the list**: takes the row off this list. The file stays in your library.

**Already in library** on a row means you already have the file.

## Options

**Options**, beside the title, holds **Edit cookies**, **Open settings** and **Skip links you already downloaded**. It also holds **Download folder** for the next downloads, and **Start or join a swap** for an admin.

## Cookies

Some Sites show their files only when you're signed in. Add the cookies your browser already holds for that Site, and Sift can download from it. Choose **Options > Edit cookies**, or open [Settings > Sites and Tunnels > Cookies](/settings/sites#sites.cookies). A download that needs cookies waits in **Needs you** until you add them.

## Where files go

A download goes in the folder set in [Settings > Downloads > Download folder](/settings/downloads#downloads.default_folder). To send the next downloads to another location, choose a folder under **Options > Download folder**. If that folder is outside your library, Sift adds the folder to your library.

[Settings > Downloads > Name template](/settings/downloads#downloads.name_template) sets what each file is called and which folder under the Download folder it goes in.

The **Connection** line under the paste box shows which Sites go through a tunnel. Click **Edit** to change it in [Settings > Sites and Tunnels > Site tunnels](/settings/sites#sites.routing).
