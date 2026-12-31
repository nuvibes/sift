---
title: Music
description: See the Songs in your files and the artists who made them.
---

Music shows the Songs in your files and their artists. To open it, click [Music](/songs) in the sidebar.

![Music in the demo library, with no song named yet](../../../assets/screens/library-music.jpg)

Sift uses music recognition to match Songs to your files. Chromaprint creates a music fingerprint of each file on the computer running Sift. AcoustID, a free online service, can then identify the Song from its fingerprint.

## How songs are found

Sift identifies Songs in two steps:

1. Sift creates a music fingerprint of each file and matches files that use the same Song. This step doesn't send anything online.
2. If you add an AcoustID key, AcoustID names the Song. Sift sends AcoustID the file's length and a fingerprint of its first two minutes, never the file itself.

Choose when Sift creates fingerprints in [Settings > Music > When music fingerprints are made](/settings/music#music.fingerprints). To name Songs, add your key in [Settings > Music > Name songs with AcoustID](/settings/music#music.lookup).

AcoustID only recognizes full Songs, not short clips. Sift can still name the Song in a short clip if a longer file in your library uses the same Song. Sift can also get a Song's name from the page you downloaded a file from. To add one yourself, use **Add song**, then **Add to** > **Song** on your files.

AcoustID adds new Songs over time, so it may recognize a file later that it doesn't recognize now. Use [Settings > Music > Ask AcoustID again](/settings/music#music.acoustid-again) to check every unrecognized file again. To check one file, use **Auto-enrich** > **Ask AcoustID again** in its menu.

## The wall of songs

Each card shows a Song's cover, artists and number of files. Click an artist to see only their Songs.

You can sort by **Newest first**, **Oldest first**, **Recently edited**, **Name A-Z**, **Name Z-A**, **Artist A-Z**, **Most files**, **Fewest files**, **Favorites first** and **Highest rated**. **Largest in total**, **Smallest in total**, **Longest in total** and **Shortest in total** use the combined size or length of a Song's files. **Filter** works the same way as on [People](/library/people/#the-people-wall), and also has **Artists**.

## A song's menu on the wall

Right-click a card, or select several, to open the menu. It has the same options as a Person's menu on [People](/library/people/#a-persons-menu-on-the-wall), such as **Hide** or **Unhide**, except for the Tag and stash-box options. Use **Merge** to combine duplicates, such as a name you typed and the name from AcoustID. Use **Don't swap** or **Allow swapping** to choose whether you can add the Song to a Swap. **Delete** removes the Song from every file but doesn't delete the files.

Merge, Rename, Share and Delete are only for admins.

## A song's page

A Song's page shows every file that uses it, with these tabs: **Files**, **Loops**, **People**, **Tags**, **Sites**, **Collections** and **History**. **Tags** shows the Tags on its files.

A file's menu on this page also has **Remove from this song** and **Choose as this song's cover**. **Options** at the top of the page has **Edit sharing**, **Merge into&hellip;**, **Delete**, and **Hide** or **Unhide**.

## Same music on a file

If other files use the same Song, the file page shows them under **Same music**. Click the heading to see all of them on Browse.
