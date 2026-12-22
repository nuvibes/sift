Use Folders to add a folder to your library, scan one again, move one or remove one. To open it, go to [Settings > Folders](/settings/library).

![The Folders pane in Settings](../../../assets/screens/settings-library.jpg)

## On this pane

The pane holds these, in this order:

- **Add a folder**: opens the folder chooser. The folder you choose is added to your library and its files are imported.
- **Your folders**: one row for each folder in your library, with its location. Click a row to see the folders inside it.
- <a id="importing.folders"></a>**Folder-specific import settings**: gives one library folder its own import settings, or leaves it on **Default**, your choices under Import tasks on Tasks and Activity. **Edit** beside a folder, or **Edit import settings** on its menu, opens them.
- <a id="library.storage_folders"></a>**Sift data**: in the Sift app on the computer running Sift, the two folders where Sift keeps its own data, separate from your media.
- <a id="library.save_folder"></a>**Save files to**: in the Sift app, the folder a file you save from Sift goes to. It's your Downloads folder unless you choose another.

## The menu on a folder

Pick several folders with Ctrl+click, Shift+click or a long press, and the bar and this menu act on all of them. A subfolder picked with its parent is scanned and enriched once, through the parent.

Click **More** at the end of a folder's row, or right-click the row, to choose one of these:

- **Scan now**: reads the folder again for new, changed and removed files.
- **Edit import settings**: opens the folder's own import settings, the ones it answers differently from the rest of the library.
- **Change location**: points this folder, and the library folders beside it, at a copy of their files somewhere else. See below.
- **Auto-enrich this folder**: looks up the folder's files on your stash-boxes. Only an admin sees it.
- **Hide** or **Unhide**: takes the folder's files into Hidden, or brings them back.
- **Edit sharing**: chooses which guests can see the folder and everything in it.
- **Don't enrich** or **Allow enrichment**: keeps the folder's files from being looked up on a stash-box, or lets them be looked up again.
- **Don't swap** or **Allow swapping**: keeps the folder's files out of a swap, or lets them be sent again.
- **Remove**: takes the folder out of your library. You confirm first, and your files stay on the disk.

## Move your library to another drive or NAS

Sift never copies, moves or deletes your files, so the copy is yours to make. Everything about each file stays: people, tags, ratings, faces, Collections, sharing, Hidden, Smart Search and the thumbnails. Nothing is imported again.

1. Copy the files to the new location with any tool. Keep the folders inside as they are. If the tool can keep the files' dates, let it. If it can't, your files are still recognized.
2. Open **More** on a library folder and choose **Change location**. Under **Old location**, choose the folder your library folders sit in, such as `\\nas-one\Stash`. Under **New location**, click **Choose** and open the folder that holds the copy, such as `\\nas-two\Stash`, then click **Show library folders**. Every library folder in the old location is listed with where it will be. Leave out any you didn't copy.
3. Press **Check the new location**. Sift lists the folders there without opening the files, and fingerprints a few of them. It shows, for each library folder, whether all its files are there, how many are missing, and which are new. A location that holds none of the files, or fewer than half, is refused. You can cancel the check at any time.
4. Press **Change location**. The folders change together, and Sift scans the new location, which finds the files it already knows. If some files were missing, you're asked first. Sift marks them missing, not forgotten, and they come back if they turn up.

Keep the old copy until the scan of the new location has finished. To go back, open **Change location** again and press **Undo**: Sift checks the old location and points the folders back at it.
