Use Faces to set up face recognition, check who Sift can recognize, and move facial fingerprints between Sift libraries. To open it, go to [Settings > Faces](/settings/faces).

You can also subscribe to a facial fingerprints file published at a web address. Sift checks the address once a day for a newer file and sends nothing about your library. A newer file replaces the older one, and the people and faces you confirmed stay.

The InsightFace models, or YuNet and ArcFace when you choose Permissive, run on the computer running Sift.

![The Faces pane in Settings](../../../assets/screens/settings-faces.jpg)

## On this pane

The first rows, with no heading, hold the switch, how thorough Sift is, when it runs, and **More settings**. The switch is only here. Identify settings on Tasks and Activity says whether it's on. Then the pane draws these groups, in this order:

- <a id="faces.people"></a>**People Sift can recognize**: everyone with confirmed faces or starter pictures, so you can check before adding someone. Type in the box over the list to find someone by name.
- <a id="faces.waiting"></a>**Waiting for a matching face**: people from a facial fingerprints file or a folder that no face in your library matches yet. Each line shows how many faces it holds, how many were confirmed, and the file or folder it came from.
- <a id="faces.packs"></a>**Facial fingerprints**: what Sift learned from the faces of the people it can recognize. They move between Sift libraries as one file, without any of your files.
- <a id="faces.folder"></a>**Creating facial fingerprints**: teach Sift many people together from photos you already keep, one subfolder for each person.
- **Start over**: delete every face Sift found.

## Rows the pane draws by hand

- <a id="faces.more"></a>**More settings**: **Edit** opens the device and models, the lowest face quality and the longest time on one file. It also holds **Group faces again** and **Identify all files again**. A download that can't connect shows why and what to check. It uses the proxy set in Windows, or in `HTTPS_PROXY`. A proxy set by an automatic configuration script isn't read.
- <a id="faces.starters"></a>**Use stash-box pictures as starters**: **Run** keeps up to five stash-box pictures of a person linked to a stash-box who has no confirmed faces.
- **Remove** and **Create a person**, at the end of each row waiting for a matching face, forget their facial fingerprints or create that person now. Nothing in your library changes when you remove one.
- <a id="faces.pack-import"></a>**Import a facial fingerprints file**: **Import file** opens the file chooser. Sift can then recognize the people in the file, and nothing is added to your library.
- <a id="faces.subscribe"></a>**Subscribe to a facial fingerprints file**: give a name and the https address of a file another Sift library publishes, and **Subscribe**. While face recognition is on, Sift checks each address once a day. Each row shows its host, how many people it holds, when it was last checked and what happened. A check that fails says why and keeps what the file brought. **Pause**, **Check now** and **Remove** are on each row. **Remove** asks whether to keep what the file brought or remove it too, with an Undo in History.
- <a id="faces.pack-export"></a>**Export your library's facial fingerprints**: **Export** saves what Sift learned about everyone it can recognize as one file. **Choose people** picks who goes in it, with **Include everyone, except the people you pick** or **Include only the people you pick**. Sift remembers your choice. Anyone with fewer than 20 confirmed faces shows a strength bar there, because Sift recognizes them less surely. The file carries each person's count, so the library that imports it shows the same bar.
- <a id="faces.pack-pictures"></a>**Include their face pictures**: facial fingerprints are numbers made by one face model, and a Sift set to a different model can't compare them. With the pictures in the file, the other library measures the faces again with its own model, so the file works anywhere. Without them, the file holds no picture of a real face.
- <a id="faces.folder-import"></a>**Import a structured folder to create facial fingerprints**: **Import folder** opens the folder chooser. Sift keeps the face it learns from each photo and never adds the photo to your library.
- <a id="faces.forget"></a>**Face data**: **Delete face data** deletes every face Sift found and everything it learned from them. Your files aren't touched.
