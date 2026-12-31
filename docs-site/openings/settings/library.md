Add, scan, move or remove the folders in your library. To open these settings, go to [Settings > Folders](/settings/library).

![The Folders pane in Settings](../../../assets/screens/settings-library.jpg)

## On this page

- **Add a folder**: choose a folder Sift imports and processes media from.
- **Your folders**: see every folder in your library and its location. Click a folder to see the folders inside it.
- <a id="importing.folders"></a>**Folder-specific import settings**: give a library folder its own import settings. Folders set to **Default** use your settings from Import tasks in Tasks and Activity. To change them, click **Edit** beside a folder, or **Edit import settings** in its menu.
- <a id="library.storage_folders"></a>**Sift data**: move the two folders Sift uses for its own data, which are separate from your media. You can only see this in the Sift app on the computer running Sift.
- <a id="library.save_folder"></a>**Save files to**: choose where the Sift app saves files you save to your device. The default is your Downloads folder.

## The menu on a folder

To select several folders, use Ctrl+click, Shift+click or a long press. The bar and the menu then apply to all of them.

Click **More** at the end of a folder's row, or right-click the row, to open its menu:

- **Scan now**: scan the folder for new, changed and deleted files.
- **Edit import settings**: give the folder its own import settings.
- **Change location**: update the folder's location after you copy its files to another drive or NAS. See the steps below.
- **Auto-enrich this folder**: look up the folder's files on your stash-boxes. Only admins can see this.
- **Hide** or **Unhide**: hide the folder's files from your own library, or show them again.
- **Edit sharing**: choose which guests can see the folder and everything in it.
- **Don't enrich** or **Allow enrichment**: choose whether Sift can look up the folder's files on your stash-boxes.
- **Don't swap** or **Allow swapping**: choose whether you can add the folder's files to a Swap.
- **Remove**: remove the folder from your library, after you confirm. This doesn't delete your files.

## Move your library to another drive or NAS

You can move your library without importing it again. Your files keep their People, Tags, ratings, faces, Collections, sharing, Hidden status, Smart Search data and thumbnails. Sift doesn't move the files for you, so copy them to the new location first.

1. Copy your files to the new location using any app. Don't rename or rearrange the folders. Keep the files' original dates if you can, but Sift can still recognize the files without them.
2. Open **More** on a library folder and choose **Change location**. Under **Old location**, choose the folder that contains your library folders, such as `\\nas-one\Stash`. Under **New location**, click **Choose** and select the folder that contains the copy, such as `\\nas-two\Stash`. Then click **Show library folders** and deselect any folders you didn't copy.
3. Click **Check the new location**. For each library folder, Sift shows how many files are missing and which are new. If the new location has fewer than half of your files, Sift doesn't let you continue. You can cancel this check at any time.
4. Click **Change location**. Sift changes every folder at the same time and scans the new location. If some files are missing, you need to confirm first. Missing files keep their details, and they come back if Sift finds them later.

Keep the old copy of your files until Sift finishes scanning the new location. To go back, open **Change location** again and click **Undo**.
