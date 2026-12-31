Set up facial recognition, see who Sift can recognize, and share facial fingerprints between Sift libraries. To open these settings, go to [Settings > Faces](/settings/faces).

You can also subscribe to a facial fingerprints file that someone publishes online. Sift checks for a new version once a day and doesn't send anything about your library. New versions replace the old one, and you keep the People and faces you confirmed.

Facial recognition runs on the computer running Sift. It uses the InsightFace models, or YuNet and ArcFace if you choose Permissive.

![The Faces pane in Settings](../../../assets/screens/settings-faces.jpg)

## On this page

At the top, you can turn on facial recognition, choose how thorough it should be and when it runs, or open **More settings**. Below that:

- <a id="faces.people"></a>**People Sift can recognize**: see everyone Sift can recognize, and how many faces Sift learned from. Use the search box to find someone by name.
- <a id="faces.waiting"></a>**Waiting for a matching face**: see People from a facial fingerprints file or folder who haven't matched a face in your library yet. Each one shows its number of faces, how many faces Sift learned from, and the file or folder it came from.
- <a id="faces.packs"></a>**Facial fingerprints**: import or export the facial fingerprints of the People Sift can recognize. The file doesn't include your media.
- <a id="faces.folder"></a>**Creating facial fingerprints**: teach Sift to recognize several People at the same time from a folder of photos, with one subfolder for each Person.
- **Start over**: delete every face Sift found.

## Other options

- <a id="faces.more"></a>**More settings**: click **Edit** to change the device, models, minimum face quality and time limit for each file. You can also use **Group faces again** and **Identify all files again**. If a model doesn't download, Sift shows why and what to check. Sift uses the proxy from Windows or `HTTPS_PROXY`, but not from an automatic configuration script.
- <a id="faces.starters"></a>**Add starter pictures from stash-boxes**: click **Add** to download up to five pictures of each Person who has a stash-box link, if Sift hasn't learned any faces for them.
- **Remove** and **Create a Person**: for anyone waiting for a matching face, delete their facial fingerprints or add them to People now. Removing one doesn't change your library.
- <a id="faces.pack-import"></a>**Import a facial fingerprints file**: click **Import file** to teach Sift to recognize the People in the file. This doesn't add anything to your library.
- <a id="faces.subscribe"></a>**Subscribe to a facial fingerprints file**: enter a name and the https address of the file, then click **Subscribe**. Sift checks for updates once a day while facial recognition is on. Each subscription shows its number of People and when Sift last checked it. If a check fails, Sift shows why and keeps the current version. You can use **Pause**, **Check now** or **Remove** on each one. When you remove a subscription, you can choose to keep the facial fingerprints it added.
- <a id="faces.pack-export"></a>**Export your library's facial fingerprints**: click **Export** to save everyone Sift can recognize to one file. To choose who to include, click **Choose People**, then **Include everyone, except the People you select** or **Include only the People you select**. Sift is less accurate for People with fewer than 20 faces it learned from, so they show a strength bar. The same bar shows in the library that imports the file.
- <a id="faces.pack-pictures"></a>**Include their face pictures**: facial fingerprints only work with the model that created them. Including the pictures lets a Sift library with a different model use the file too. If you leave this off, the file doesn't include any pictures of faces.
- <a id="faces.folder-import"></a>**Create facial fingerprints from a folder**: click **Import folder** and choose a folder. Sift learns the face in each photo, but doesn't add the photos to your library.
- <a id="faces.forget"></a>**Face data**: click **Delete face data** to delete every face Sift found and every facial fingerprint. This doesn't change your files.
