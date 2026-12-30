---
title: Browse
description: Every file in your library on one wall, with its search, filters, orders, folders and the player.
---

Browse shows every file in your library on one wall, newest first. To open it, click [Browse](/browse) in the sidebar.

![Browse, with photos and videos from the demo library on the wall](../../../assets/screens/library-browse.jpg)

Smart Search finds files by what they look like, with the SigLIP 2 model on the computer running Sift. A search sends nothing about your files anywhere else.

## The wall

Each tile is a file. Point at a video to preview it, and click a tile to open the file over the wall (see [The file page](/library/browse/#the-file-page)).

The bar at the top of every wall holds the same controls. [Filter](/library/browse/#filter-the-wall), [Sort by](/library/browse/#sort-the-wall) and [Search](/library/browse/#search-and-smart-search) each have a section below, and **Ctrl+F** jumps to the search box. **Preview everything visible** plays every video tile on screen together. **Unlock Hidden** puts the files in Hidden on the wall after you enter your PIN. **Add** adds files, or a link to download.

Under the wall, the page controls move a page at a time, and **Go to a position** jumps to any page.

To select several files, hold the pointer down on a tile, then click the others. **Ctrl** and **Shift** work from the first click. A bar appears with what you can do to all of them, with the number selected and the space they take together. **Esc** clears the selection.

## Search and Smart Search

Type in **Search** and the wall shows the files that match your words. As you type, the list under the box offers matching filters, things in your library and your recent searches. **Clear** beside **Recent** forgets them all, and the cross on one row forgets that one.

A search can name a field, so `tags:Beach media:image` finds the photos tagged Beach. Open the filter panel and the chips under the bar show each part of the search. Click a chip to change it.

Click the sparkle beside the box, **Smart Search**, to find files by what's in them. Then `a red car at night` finds files that look like that, whatever their names say. Click **Search for the words** to go back to a plain search.

Smart Search needs its models, and Sift describes each file first. Download them and turn it on in [Settings > Smart Search > Search by describing what you want](/settings/semantic#semantic.enabled).

## Filter the wall

**Filter** opens a panel of columns, each a list of values with how many files have each one. Select a value to filter the wall by it. The arrows at the panel's sides show more columns, and each column's heading chooses which column it shows.

To keep a filter type at the top of a heading's list, point at it, then press its pin or **Ctrl + P**. Each kind of page keeps its own pins, and they follow you to every computer.

Most columns are what their names say, such as Media type, Tags, People, Folder, Rating, Loops and Duration. So are Resolution, File size, File type, Orientation, Added, Released, Video codec and Audio codec. The people in a file have columns too: Gender, Hair color, Eye color, Ethnicity, Nationality, Breast type, Height and Age. A few need a word:

- **O count**: how many times you pressed the O counter on a file.
- **View status**: whether you have watched or opened the file.
- **Enriched by**: what filled in a file without you, such as a stash-box, a face, a folder name or a watermark.
- **Created by**: where the file came from, such as a download, a swap, a library folder, or Sift compressing or editing it.
- **Sharing status**: whether a guest can see the file (**Shared**), is kept from it (**Restricted**), or neither (**Not shared**). Only an admin sees this column.
- **Asked a stash-box**: when a stash-box was last asked about the file, or that it's kept local.
- **Failed**: what Sift couldn't create for the file, such as its thumbnail, hover preview or facial fingerprints.
- **Network**: the network the file's Site belongs to.
- **Usernames**: the Usernames the file is filed under.
- **Artists**: the artists of the file's song.
- **Career start**: the year a person in the file started their career.
- **PMV creator**: who created a file that's a music video cut from other videos.

Each value you choose appears as a chip on the bar. Click a chip to choose how it matches: **any of**, **all of**, **none of**, **has any** or **has none**. Click its cross to remove it, or **Clear all** to remove every chip.

The bar shows while the filter panel is open. To keep it on screen, click **Pin the filters bar** at its end. While any filter is on, the **Filter** button is in your accent color, and pointing at it tells you how many are on.

The **Tags**, **People**, **Sites**, **Collections**, **Photo Sets** and **Music** columns each start with two rows, such as **Has tags** and **No tags**. They find the files that have any, or none. Click the chip to swap one for the other. On the People, Sites, Collections and Photo Sets pages, the **Tags** column starts the same way.

## Save a filter

A saved filter keeps what is filtering the wall under a name, so one click brings the filter back:

1. Filter the wall the way you want it.
2. Click **Add to saved filters** at the end of the filters bar.
3. Enter a name and click **Save**.

Your saved filters are at the foot of the filter panel. Click one to apply it. The one in use is in your accent color. Its menu has **Edit**, **Rename**, **Update from current filters**, **Open this page with this filter** and **Delete**. **Update from current filters** keeps what is filtering the wall now under the same name. **Open this page with this filter** applies the filter each time you open the page with nothing filtered. To see everything, open the filter panel and click **Clear all**. Each page opens with one at most, and a person's or a Site's own page never does.

A saved filter can name a tag, person, Site, Collection, Photo Set, song or folder. When you delete the last thing it names, Sift deletes the saved filter too, and App History records it. A saved filter that holds something else keeps the deleted one, and its chip shows that it doesn't exist.

## Sort the wall

**Sort by** offers **Name A-Z**, **Name Z-A**, **Longest**, **Shortest**, **Largest file**, **Smallest file**, **Recently viewed**, **Most viewed** and **Highest O count**. These need a word:

- **Closest match**: the files that best match your search words first. It's offered while you search.
- **Similarity**: the files closest to a Smart Search or to one file first. It's available after a Smart Search or **Show similar** on a file.
- **Newest first** and **Oldest first**: by when a file was imported into your library.
- **Recently edited**: the files whose name, fields, cover, tags or stars changed most recently first.
- **Favorites first**: the files in your Favorites first, newest first among them, then the rest.
- **Highest rated**: the files with the most stars first, and the unrated last.
- **Random**: a shuffled order that holds while you page. **Shuffle again** draws a new one.

Sift keeps the order you choose for every wall of files. On [Favorites](/favorites), the menu adds **Recently favorited** and **Oldest favorited**, by when you added each file there.

## Browse by folder

Click the folder beside the **Browse** heading to see your library as folders instead of tiles. Inside a folder, the wall shows its files, with the folders inside it above them. Click **Back to tiles** to return.

Three buttons beside the folders show them as a list, in columns or as tiles. An admin also sees **Create folder**.

Right-click a folder for its menu. Most rows match a file's menu (see [A file's menu](/library/browse/#a-files-menu)) and act on every file under the folder. These are the folder's own:

- **Move to&hellip;** and **Rename**: move or rename the folder on the disk.
- **Move folder&hellip;**: move the folder to another drive or NAS, where it becomes a library folder of its own. Sift moves the files, and they keep their People, tags and History.
- **Rename files in this folder**: renames every file in it to a pattern you choose.
- **Add to**: a **Person** or **Site** names the folder as that person or Site. The other rows add every file under it to a Collection, Photo Set, tag or song.
- **Auto-enrich this folder** and **Scan this folder**: ask the stash-boxes about the files under it, or read it from the disk again.
- **Offer in a swap**: picks the folder for a swap, with every file under it.
- **Properties**: what Sift has recorded about the folder, its size on disk among it.
- **Delete**: deletes the folder and the files in it from your disk, after you confirm. Nothing goes to the Recycle Bin, so you can't get the files back.

Select several folders the way you select files: hold the pointer down on one, then click the others, or use **Ctrl** and **Shift**. Right-click one of the selected folders for the rows that act on all of them.

A folder you added in [Settings > Folders](/settings/library) has no Move to, Rename or Delete here. Right-click the empty space of a folder for **Create folder** and **Properties**.

## A file's menu

Right-click a tile, or click the three dots on the file page, to open a file's menu. A right-click selects nothing, and the menu acts on that file. When the tile is part of your selection, the menu acts on the whole selection. The top of the menu shows how many files you're acting on. Some rows appear only on one file, and some only for an admin. The ones that need more than their name:

- **Show similar**: shows the files that look most like this one, closest first.
- **Pin**: keeps the file at the top of the wall it's pinned on.
- **Copy link**: copies the file's address in Sift.
- **Open in Explorer**: opens the file's folder in Windows Explorer with the file selected. Only an admin sees this row, in the Sift app. When the app shows a library on another computer, the row works only for a file on a network share you can reach.
- **Save to device**: saves a copy of the file to the device you're using.
- **Trim** (a video) or **Modify** (a photo): opens the editor, which saves the result as a new file.
- **Run task**: runs **Scan now**, **Generate now** or **Identify now** on this file alone.
- **Auto-enrich**: asks the stash-boxes about the file and keeps an exact match, from **All stash-boxes** or one box. **AcoustID** names the file's song, and **Ask AcoustID again** asks about a song it didn't know.
- **Enrich**: shows what the stash-boxes answer, so you choose the match yourself.
- **Don't enrich** or **Allow enrichment**: stops or allows looking up the file outside the computer running Sift.
- **Don't swap** or **Allow swapping**: keeps the file out of a swap, or offers it again.
- **Share**: choose the Users who see the file.
- **Hide** or **Unhide**: moves the file into Hidden for you, or brings it back. A locked file shows **Unlock** instead.
- **Remove**: takes the file out of Sift. **Remove from Sift** keeps it on your disk, and **Delete from disk** deletes it there too.

**Remove from Sift** keeps the file and every copy of it out of later scans, even after you move or rename it. To bring files back, select them under [Skipped](/library/organize/#quarantined-and-skipped-files) and click **Try again**. Removing a folder from your library forgets which of its files you removed, so adding the folder again brings every file back. A picture inside a ZIP file can't be deleted from disk, because Sift doesn't change ZIP files.

Move, Rename, Trim, Modify, Create GIF and Compress need a folder Sift can write in.

## The file page

Click a tile to open the file over the wall. The address is the file's own, so you can send it or open it again later.

Under the picture or video are the file's name, the heart, the stars, the O counter and **Add to**. **More for this file** opens the file's menu. Further down are the people, Sites, tags and song on the file. **Who is in this file** shows each face Sift found, and **Same music** the files that share its song. **File info** has three tabs: **About** for the location and fields, **Media** for size, format and codecs, and **History**.

## The player

A video plays on the file page. Point at any control to see its name, or why it's dimmed. **Pause**, **Unmute** and **Leave full screen** take the place of their opposites. The keys:

| Key | What it does |
|---|---|
| **Space** | Play and pause. |
| **S** | Shuffle: **Previous** and **Next** go through the wall in a random order. |
| **R** | Switch between **Repeat all**, **Repeat one** and **Stop at the end**. |
| **M** | Mute and unmute. |
| **F** | Full screen. |
| **I** | **Open mini player**. |
| **A** | **Open audio player**, for the sound alone. |
| **L** | Mark a stretch for **Save as Loop**. |

**More controls** opens the rest. **Clip** keeps the last few seconds you watched as a new file. **Screenshot** saves **This frame**, **The player** or **The whole window**. **Quality** chooses the size the video plays at, where the file has more than one. **Randomize** opens a random file from the wall, and **Stats for nerds** shows the video's technical details.

## The mini player

The mini player keeps a video playing in a corner while you browse, search or open another screen. Drag it by its top edge, and resize it from its edges. The audio player keeps only the sound playing, in a bar at the foot of the page. **Back to full size** returns either one to the file page, and **Close** stops it.

In the Sift app, **Keep on top** moves the mini player into a window of its own that stays above your other windows. You can watch while you work in another program. Next and Back still follow the list you opened it from. Close that window, and the video comes back to the corner at the moment it had reached.

[Settings > Playback > Remember where you left off](/settings/playback#playback.resume_enabled) decides whether a video you open again starts where you stopped.
