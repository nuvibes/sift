---
title: Music
description: The songs your files carry, found by their sound, and the artists who made them.
---

Music lists the songs your files carry, with the artists each song credits. To open it, click [Music](/songs) in the sidebar.

![Music in the demo library, with no song named yet](../../../assets/screens/library-music.jpg)

Sift recognizes a song by its sound with Chromaprint, which creates a music fingerprint of each file on the computer running Sift. AcoustID, a free online service, can name the song from that fingerprint.

## How songs are found

Sift finds songs in two steps:

1. Sift creates a music fingerprint, a short summary of each file's sound, without sending anything anywhere. Files whose fingerprints line up share a song.
2. With your AcoustID key added, AcoustID names the song. Sift sends AcoustID the fingerprint of the first two minutes and the file's length, never the file.

Choose when fingerprints are made in [Settings > Music > When music fingerprints are made](/settings/music#music.fingerprints). Turn on naming, and add your key, in [Settings > Music > Name songs with AcoustID](/settings/music#music.lookup).

AcoustID names whole songs, not short clips. A short clip gets its song from a longer file it shares the song with. A song can also come from a download page that names it, or from you. **Add song** creates a song, and **Add to** > **Song** puts a song on files.

AcoustID learns new songs over weeks, so a file it didn't know is worth asking about again later. [Settings > Music > Ask AcoustID again](/settings/music#music.acoustid-again) does that for every file waiting, and **Auto-enrich** > **Ask AcoustID again** in a file's menu does it for one file at any time.

## The wall of songs

Each card shows the song's cover, or a music note, and how many files carry it, with the artists it credits under its name. Click an artist to filter the wall to that artist's songs.

**Sort by** offers **Newest first**, **Oldest first**, **Recently edited**, **Name A-Z**, **Name Z-A**, **Most files**, **Fewest files**, **Favorites first** and **Highest rated**. Four more add up every file under each song: **Largest in total**, **Smallest in total**, **Longest in total** and **Shortest in total**. **Filter** works as it does on [People](/library/people/#the-people-wall). **Artist A-Z** orders the songs by their first artist, with songs that credit nobody last, and **Artists** in **Filter** picks the artists a song credits.

## A song's menu on the wall

Right-click a card, or select several, to open the menu. It has the rows of a person's menu on [People](/library/people/#a-persons-menu-on-the-wall), such as **Hide** or **Unhide**. A song carries no tags of its own and no stash-box knows one, so it has no Tag or stash-box rows. **Merge** folds songs into one, such as a name you typed and the one AcoustID gave. **Don't swap** or **Allow swapping** keeps the song out of a swap, or offers the song again. **Delete** takes the song off every file carrying it and leaves their Music field empty, and the files themselves aren't touched.

Only an admin sees Merge, Rename, Share and Delete.

## A song's page

The page shows every file that carries the song, with the tabs **Files**, **Loops**, **People**, **Tags**, **Sites**, **Collections** and **History**. Its **Tags** tab shows the tags on its files.

A file's menu on this page has two more rows, **Remove from this song** and **Choose as this song's cover**. **Options** at the top of the page holds **Edit sharing**, **Merge into&hellip;**, **Delete**, and **Hide** or **Unhide**.

## Same music on a file

When other files share a file's song, the file page shows them in a strip called **Same music**, closest first. Click its heading to see every one of them on the Browse wall.
