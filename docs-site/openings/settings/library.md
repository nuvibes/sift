Folders is the list of folders Sift imports your files from. To open it, go to [Settings > Folders](/settings/library).

Come here to add a folder to your library, scan one again, or remove one. Sift imports what is in a folder you add, and new files as they appear in it.

![The Folders pane in Settings](../../../assets/screens/settings-library.jpg)

## On this pane

The pane holds these, in this order:

- **Add a folder**: opens the folder chooser. The folder you choose is added to your library and its files are imported.
- **Your folders**: one row for each folder in your library, with its location. Click a row to see the folders inside it.
- <a id="library.storage_folders"></a>**Sift data**: in the Sift app on your computer, the two folders where Sift keeps its own data, separate from your media.
- <a id="library.save_folder"></a>**Save files to**: in the Sift app, the folder a file you save to your computer goes to. It's your Downloads folder unless you choose another.

## The menu on a folder

Pick several folders with Ctrl+click, Shift+click or a long press, and the bar and this menu act on all of them. A subfolder picked with its parent is scanned and enriched once, through the parent.

Click **More** at the end of a folder's row, or right-click the row, to choose one of these:

- **Scan now**: reads the folder again for new, changed and removed files.
- **Change location**: points this folder, and the library folders beside it, at a copy of their files somewhere else. See below.
- **Auto-enrich this folder**: looks up the folder's files on your stash-boxes. Only an admin sees it.
- **Hide** or **Unhide**: takes the folder's files into Hidden, or brings them back.
- **Sharing**: chooses which guests can see the folder and everything in it.
- **Visibility**: shows who can see the folder and what decides it.
- **Don't enrich** or **Allow enrichment**: keeps the folder's files from being looked up on a stash-box, or lets them be looked up again.
- **Don't swap** or **Allow swapping**: keeps the folder's files out of a swap, or lets them be sent again.
- **Remove**: takes the folder out of your library. You confirm first, and your files stay on the disk.

## Move your library to another drive or NAS

Sift never copies, moves or deletes your files, so the copy is yours to make. Everything about each file stays: people, tags, ratings, faces, collections, sharing, Hidden, Smart Search and the thumbnails. Nothing is imported again.

1. Copy the files to the new place with any tool. Keep the folders inside as they are. If the tool can keep the files' dates, let it; if it can't, your files are still recognized.
2. Open **More** on a library folder and choose **Change location**. Type the old place, which is the folder your library folders sit in, such as `\\nas-one\Stash`. Type the new one, such as `\\nas-two\Stash`, then click **Find library folders**. Every library folder under the old place is listed with where it will be. Leave out any you don't want to move.
3. Press **Check the new place**. Sift lists the folders there without opening the files, and fingerprints a few of them. It says, for each library folder, whether all its files are there, how many are missing, and which are new. A place that holds none or almost none of the files is refused. You can cancel the check at any time.
4. Press **Change location**. The folders change together, and Sift scans the new place, which finds the files it already knows. If some files were missing, you are asked first: they are marked missing, not forgotten, and come back if they turn up.

Keep the old copy until the scan of the new place has finished. To go back, open **Change location** again and press **Undo**: Sift checks the old place and points the folders back at it.
