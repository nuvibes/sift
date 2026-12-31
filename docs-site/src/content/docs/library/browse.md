---
title: Browse
description: Search, filter, sort and watch every file in your library.
---

Browse shows every file in your library, with the newest first. To open it, click [Browse](/browse) in the sidebar.

![Browse, with photos and videos from the demo library on the wall](../../../assets/screens/library-browse.jpg)

Smart Search finds files using natural language descriptions. It uses the SigLIP 2 model, which runs on the computer running Sift, so nothing about your files leaves it.

## The wall

Each tile is a file. Point at a video to preview it, or click a tile to open the file (see [The file page](/library/browse/#the-file-page)).

Every page of files has the same controls at the top. [Filter](/library/browse/#filter-the-wall), [Sort by](/library/browse/#sort-the-wall) and [Search](/library/browse/#search-and-smart-search) each have their own section below. **Preview everything visible** plays every video on screen at the same time. **Unlock Hidden** shows your hidden files after you enter your PIN. Use **Add** to add files or download a link. Press **Ctrl+F** to go to the search box.

Use the controls at the bottom to change pages, or **Go to a position** to jump to any page.

To select several files, press and hold one tile, then click the others. You can also use **Ctrl** and **Shift**. A bar shows how many files you selected, their total size and what you can do with them. Press **Esc** to clear your selection.

## Search and Smart Search

Type in **Search** to find files that match your words. Sift also suggests filters, matches from your library and your recent searches as you type. Click **Clear** beside **Recent** to delete all of your recent searches, or the X beside one to delete only that search.

You can also search a specific field. For example, `tags:Beach media:image` finds photos tagged Beach. Open the filter panel to see each part of your search as a chip, and click a chip to change it.

Click the sparkle icon beside the search box to turn on **Smart Search**, which finds files using natural language descriptions. For example, `a red car at night` finds files that show one, whatever their filenames are. Click **Search for the words** to go back to a normal search.

Smart Search needs to download its models and process your files before you can use it. Turn it on in [Settings > Smart Search > Search by describing what you want](/settings/semantic#semantic.enabled).

## Filter the wall

**Filter** opens a panel of filters, with the number of files that match each one. Select a filter to apply it. Use the arrows at the sides of the panel to see more columns, and click a column's heading to change which filters it shows.

To keep a filter type at the top of the list, point at it and click its pin or press **Ctrl + P**. Each kind of page has its own pins, and they're the same on every device you sign in on.

Most filters are self-explanatory, such as Media type, Tags, People, Folder, Rating, Loops and Duration. The same goes for Resolution, File size, File type, Orientation, Added, Released, Video codec and Audio codec. You can also filter by details about the People in a file: Gender, Hair color, Eye color, Ethnicity, Nationality, Breast type, Height and Age. These filters need more explanation:

- **O count**: how many times you used the O counter on a file.
- **View status**: whether you've viewed the file.
- **Enriched by**: what added details to a file, such as a stash-box, facial recognition, a folder name or a watermark.
- **Created by**: how the file got into your library, such as a download, a Swap, a library folder, or an edit you made in Sift.
- **Sharing status**: whether guests can see the file (**Shared**), can never see it (**Restricted**), or neither (**Not shared**). Only admins can see this filter.
- **Asked a stash-box**: when Sift last looked up the file on a stash-box, or whether lookups are off for it.
- **Failed**: what Sift couldn't create for the file, such as its thumbnail, hover preview or facial fingerprints.
- **Network**: the network the file's Site belongs to.
- **Usernames**: the usernames on the file.
- **Artists**: the artists of the file's Song.
- **Career start**: the year a Person in the file started their career.
- **PMV creator**: the creator of a PMV, a music video edited together from other videos.

Each filter you select appears as a chip on the bar. Click a chip to choose how it matches: **any of**, **all of**, **none of**, **has any** or **has none**. Click the X on a chip to remove it, or **Clear all** to remove every filter.

The filters bar shows while the filter panel is open. Click **Pin the filters bar** to always show it. The **Filter** button changes to your accent color while you're using filters. Point at it to see how many.

The **Tags**, **People**, **Sites**, **Collections**, **Photo Sets** and **Music** columns each start with two options, such as **Has tags** and **No tags**. Click the chip to change from one to the other. The **Tags** column works the same way on the People, Sites, Collections and Photo Sets pages.

## Save a filter

Save the filters you use often, so you can apply them again with one click:

1. Select the filters you want.
2. Click **Add to saved filters** at the end of the filters bar.
3. Enter a name and click **Save**.

Your saved filters are at the bottom of the filter panel. Click one to apply it. The one you're using shows in your accent color. Each saved filter has a menu with **Edit**, **Rename**, **Update from current filters**, **Open this page with this filter** and **Delete**. **Update from current filters** replaces the saved filter with the filters you're using now. **Open this page with this filter** applies it automatically each time you open the page. Each page can have one of these, but a Person's or Site's own page can't. To see everything again, open the filter panel and click **Clear all**.

A saved filter can use a Tag, Person, Site, Collection, Photo Set, Song or folder. If you delete everything a saved filter uses, Sift deletes the saved filter too and adds it to App History. If you delete only part of it, Sift keeps the saved filter and marks the missing part.

## Sort the wall

You can sort by **Name A-Z**, **Name Z-A**, **Longest**, **Shortest**, **Largest file**, **Smallest file**, **Recently viewed**, **Most viewed** and **Highest O count**. These need more explanation:

- **Closest match**: the files that best match your search. Only available while you're searching.
- **Similarity**: the files most similar to your Smart Search, or to a file you used **Show similar** on.
- **Newest first** and **Oldest first**: the date you imported the file.
- **Recently edited**: the date you last changed the file's name, details, cover, Tags or rating.
- **Favorites first**: your Favorites first, then everything else, with the newest first in each.
- **Highest rated**: the files with the highest rating first, and unrated files last.
- **Random**: a random order that stays the same as you change pages. Click **Shuffle again** for a new one.

Sift remembers the order you choose. [Favorites](/favorites) also has **Recently favorited** and **Oldest favorited**, which use the date you added each file to your Favorites.

## Browse by folder

Click the folder icon beside **Browse** to browse your library by folder. Each folder shows the folders inside it, followed by its files. Click **Back to tiles** to go back to all of your files.

Use the three buttons beside the folders to show them as a list, columns or tiles. Admins can also use **Create folder**.

Right-click a folder to open its menu. Most options are the same as a file's menu (see [A file's menu](/library/browse/#a-files-menu)) and apply to every file in the folder. These options are only for folders:

- **Move to&hellip;** and **Rename**: move or rename the folder on your disk.
- **Move folder&hellip;**: move the folder to another drive or NAS as its own library folder. Sift moves the files for you, and they keep their People, Tags and History.
- **Rename files in this folder**: rename every file in the folder using a filename template.
- **Add to**: add every file in the folder to a **Person**, **Site**, Collection, Photo Set, Tag or Song.
- **Auto-enrich this folder** and **Scan this folder**: look up the folder's files on your stash-boxes, or scan the folder again.
- **Offer in a swap**: add the folder and every file in it to a Swap.
- **Properties**: details about the folder, including its size on disk.
- **Delete**: permanently delete the folder and every file in it from your disk, after you confirm. The files don't go to the Recycle Bin, so you can't restore them.

You can select several folders the same way you select files. Press and hold one folder and click the others, or use **Ctrl** and **Shift**. Then right-click any of them to see what you can do with your whole selection.

The folders you added in [Settings > Folders](/settings/library) don't have Move to, Rename or Delete here. Right-click an empty area inside a folder for **Create folder** and **Properties**.

## A file's menu

Right-click a tile, or click the three dots on the file page, to open a file's menu. If you selected several files, the menu applies to all of them and shows how many at the top. Some options are only for one file, and some are only for admins. These need more explanation:

- **Show similar**: find the files that look most like this one.
- **Pin**: keep the file at the top of the page.
- **Copy link**: copy the link to the file in Sift.
- **Open in Explorer**: show the file in Windows Explorer. This is only for admins in the Sift app. If your library is on another computer, it only works for files on a network share you can open.
- **Save to device**: save a copy of the file to the device you're using.
- **Trim** (a video) or **Modify** (a photo): edit the file and save the result as a new file.
- **Run task**: run **Scan now**, **Generate now** or **Identify now** on this file only.
- **Auto-enrich**: look up the file on **All stash-boxes** or one of them, and apply exact matches automatically. **AcoustID** names the file's Song. Use **Ask AcoustID again** if AcoustID didn't recognize it before.
- **Enrich**: look up the file on your stash-boxes and choose the match yourself.
- **Don't enrich** or **Allow enrichment**: choose whether Sift can look up the file on stash-boxes and other online services.
- **Don't swap** or **Allow swapping**: choose whether you can add the file to a Swap.
- **Share**: choose who can see the file.
- **Hide** or **Unhide**: hide the file from your own library, or show it again. If the file is locked, this shows **Unlock** instead.
- **Remove**: choose **Remove from Sift** to keep the file on your disk, or **Delete from disk** to delete it.

After you use **Remove from Sift**, Sift skips the file and all of its copies in later scans, even if you move or rename them. To add files back, select them in [Skipped](/library/organize/#quarantined-and-skipped-files) and click **Try again**. If you remove a folder from your library and add it again, every file in it comes back. You can't delete a picture inside a .zip file from disk, because Sift doesn't change .zip files.

Move, Rename, Trim, Modify, Create GIF and Compress only work in folders that Sift can write to.

## The file page

Click a tile to open a file. Each file has its own link, so you can copy it or open it again later.

The file's name, Favorites heart, rating, O counter and **Add to** are below the picture or video. **More for this file** opens the file's menu. Further down, you can see the file's People, Sites, Tags and Song. **Who is in this file** shows the faces Sift found, and **Same music** shows other files with the same Song. **File info** has three tabs. **About** shows the file's location and details, **Media** shows its size, format and codecs, and **History** shows what happened to it.

## The player

Videos play on the file page. Point at any control to see what it does, or why it isn't available. **Pause**, **Unmute** and **Leave full screen** replace **Play**, **Mute** and **Full screen** while they apply. You can also use these keys:

| Key | What it does |
|---|---|
| **Space** | Play or pause. |
| **S** | Turn shuffle on or off. **Previous** and **Next** then play files in a random order. |
| **R** | Change between **Repeat all**, **Repeat one** and **Stop at the end**. |
| **M** | Mute or unmute. |
| **F** | Full screen. |
| **I** | **Open mini player**. |
| **A** | **Open audio player**, which only plays the sound. |
| **L** | Mark the start and end of a section to use **Save as Loop**. |

**More controls** has everything else. **Clip** saves the last few seconds you watched as a new file. **Screenshot** saves **This frame**, **The player** or **The whole window**. Use **Quality** to change the resolution when a video has more than one. **Randomize** opens a random file, and **Stats for nerds** shows technical details about the video.

## The mini player

The mini player keeps a video playing in the corner while you use the rest of Sift. Drag its top edge to move it, or its other edges to resize it. The audio player only plays the sound, from a bar at the bottom of the page. Click **Back to full size** to go back to the file page, or **Close** to stop playing.

In the Sift app, **Keep on top** moves the mini player to its own window. It stays on top of your other windows while you use other apps. Next and Back play files from the same list. When you close the window, the video continues in the mini player from the same point.

To choose whether videos resume where you stopped, use [Settings > Playback > Remember where you left off](/settings/playback#playback.resume_enabled).
