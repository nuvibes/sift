# Changelog

What each release of Sift changes, newest first. A version's section is its release notes. The
release page and the Updates screen show it whole, or its first notes and a link to the rest when
it's long. Changes land under Unreleased and move into a version's section, dated, when that version
is published.

## 0.2.9 - 2026-12-31

### ✨ Changes & Performance Improvements

**Speed**

- `dcf128493` **What you do in Sift no longer waits behind running tasks.** With twelve tasks
  waiting to save, a change you made took 541 ms to save. It now takes 33 ms.
- `13c55f4f5` **App History opens much faster when Hidden is locked.** With 1.1 million entries, the
  first page took 10 seconds. It now takes 0.7 seconds.
- `5ca2b7960` **App History opens much faster for guests.** With 60,000 files, the first page took
  up to 358 ms. It now takes up to 13 ms.
- `b4c9d23ab` `f10e7255c` **The History page of a Site, Tag, Song or Collection opens at least twice
  as fast.** With 80,000 files, a Site's History took 314 ms and now takes 103 ms. A Tag's took 164
  ms and now takes 77 ms.
- `a194ad887` **Browse opens faster when you filter by many folders.** With 32 folders, the newest
  files took 1.6 seconds to appear and now take 0.2 seconds. Filtering by more than about 64 folders
  no longer shows an error.
- `ea7a234c6` **Selecting several filters quickly no longer slows Browse down.** Sift stops the
  previous search when you select another filter. Before, it finished every search first.
- `d9b914f36` **Random opens faster for guests.** With 240,000 files, the first page took 74 ms and
  now takes 5 ms. A guest's saved Random filters and old links show a new order once after this
  update.
- `0d21bcda1` **The first Smart Search after Sift starts is faster.** In the best case, a search
  shortly after a start went from 890 ms to 145 ms.
- `9a36d598b` **Sift processes files for Smart Search faster while other tasks are running.** On a
  busy computer it went from 107 to 198 files a second.
- `84af7f8e0` **Recaps opens faster.** With 471 recaps and Hidden locked, the list took 6.6 seconds.
  It now takes 1.8 seconds.
- `d45c2b4d1` **Updating the search index no longer holds up everything else.** Adding 600 files to
  the index took 12.8 seconds and now takes 0.5 seconds. Other changes waited up to 1.3 seconds and
  now wait up to 29 ms.
- `9a7a2764b` **Open pages send far fewer requests while Sift imports files.** In two minutes of an
  import, Browse sent 176 requests. It now sends 39.
- `e3543e177` **`Settings > Folders` opens without waiting for your network folders.** Each network
  folder could delay the list by up to 1.5 seconds.
- `32c5da5a5` **The Faces and Smart Search settings no longer wait for the models to start.** On a
  busy computer that could take up to a minute.

**Large changes**

- `8c8dc9c3c` **A guest sees a large share almost immediately, even while tasks are running.** 7,355
  shared files reach the guest in under a second while eight tasks are saving.
- `7513426b6` **Taking back a large share no longer keeps you waiting.** In a library of 200,000
  files it takes 0.03 seconds. The guest can still see some of the files until the task in Activity
  finishes.
- `94c2a6061` **Sharing several things together is faster.** Sharing 500 files with a group of five
  guests took 37 seconds. It now takes 3 seconds.
- `b96fbfcd5` **You can keep using Sift while it removes a library folder.** While Sift removed a
  folder of 35,000 files, other changes usually took 3 ms. The longest took 8.6 seconds.
- `50dab8fe8` **Hiding a large folder no longer holds up everything else.** While Sift hid 56,000
  files, other changes waited up to 1.1 seconds. They now wait up to 40 ms.
- `252e88c12` **Unhiding a large folder no longer holds up everything else.** With 34,000 files,
  other changes now wait up to 39 ms.
- `b35e73588` **A second large move starts without waiting for the first.** Moving a folder of
  15,800 files during another large move took 38 seconds to start. It now takes 0.7 seconds.
- `7895ac9be` `a8dbdf09b` **Deleting a folder or Site during a large move no longer holds up
  everything else.** Other changes waited up to 27 seconds for a folder and 29 seconds for a Site.
  They now wait up to 0.3 seconds.
- `45f010d90` **Merging People with a long History is much faster.** A merge with 2,000 History
  entries took 65 seconds. It now takes 1.4 seconds.

**Tasks and Activity**

- `287ac6a81` **Tasks and Activity is now one table.** Each row shows a task's status, progress,
  time left, last run and schedule. Every task also has the same name in the table, the Task Queue
  and App History.
- `30a72906c` **Tasks and Activity always agree about a task.** Its status, the files left and the
  time left are now worked out once for every page.
- `e8e700e34` **A task that only finishes some of its work now says Partly done.** A move that
  leaves files where they were counts the files for each reason. A task with nothing to do no longer
  adds a line to App History.
- `2ac27f671` **A busy drive no longer holds up tasks for files on other drives.**
- `9c22fad26` **Sift now gives more workers to the tasks that finish faster with them.** It measures
  how long each kind of task takes, and adjusts while the tasks run.
- `cb0bcc8c4` **Fast drives now read more files at the same time.** Sift uses the highest number of
  simultaneous reads that doesn't slow the drive down.
- `54a4a2746` **Every number in Concurrency is now Automatic or Manual.** Automatic uses the
  benchmark's results. Numbers you set yourself stay Manual.
- `650a59137` **Eco mode keeps to its limit.** Six background tools used more than 5 CPU cores
  together in eco mode. They now use 1.2 cores.

**Browsing**

- `2ce9e0832` **New files appear on the page automatically while Sift imports them.** The files
  you're looking at stay where they are, and your selection doesn't change.
- `59c3b94bc` **Pages keep their layout while they load.** Placeholders have the same size and
  position as the content that replaces them.
- `52650ca4c` **Importing tiles are now off by default.** You can turn them on in
  `Settings > Appearance > Importing tiles`.
- `10cc4b997` **Right-clicking a file no longer selects it.** The menu acts on the file you
  right-clicked, or on your selection if the file is part of it.
- `b0cb484cc` **A file's History now shows the newest entry first.**
- `e737d335f` **Changing the Smart Search models now processes every file Smart Search is on for.**
  Before, it only processed the files that the previous models had already processed.

**History and wording**

- `317cee25b` **History now shows the current names of things.** If something was deleted, History
  shows its last name. The entries for a rename or a merge keep the names from that time.
- `several commits` **Pages, settings and messages are now in plainer sentences.** Names such as
  Person, Tag and Song always start with a capital letter. When Sift doesn't know the time left yet,
  it says Estimating instead of Calculating.

**Faces and Smart Search**

- `f3e2eeaa1` **Groups of faces that mostly aren't faces now come last.** The groups are still
  listed, and every count stays the same.
- `4f982d159` `c1dc9b10c` **Sift processes new files only once while the Smart Search models
  change.** The files appear in Smart Search after the change. While the change is on hold, Sift
  processes new files with your current models.

### 🆕 Additions and New Features

**Selecting files**

- `b161e241c` **You can select every file that matches your filters, on every page.** You can then
  tag, rate, favorite, pin, share, hide, move or delete those files, or add the files to People,
  Sites, Collections, Photo Sets and Songs. Activity shows the task.
- `ff9897435` **You can remove a Tag from every selected file in one step.** Add to shows the Tags
  that all of your selected files already have, and selecting a Tag again removes it. This also
  works for Collections, Photo Sets and Songs.

**Tasks and Activity**

- `42afe7743` **Tasks that run as files are imported now also process older files they missed.**
  This starts by itself, including the first time you start Sift after this update. A run you cancel
  stays canceled until you click Run now or change the task's settings.
- `275f83e58` **You can run, pause, resume or cancel all of your tasks together.** Run all tells you
  which tasks started, and why any others didn't.
- `add67d557` **Activity shows when Sift is still updating what Users see.** This appears after you
  share, hide or move at least 4,000 files.
- `fe07a922a` **Browse shows how many files are being imported.** Point at the count to see the time
  left.

**Folders and moving files**

- `several commits` **Sift now works with files whose full path is longer than Windows' limit of 260
  characters.** You can scan, play, edit, delete, back up and swap these files without changing a
  Windows setting.
- `d9143d4e5` **You can choose where finished files move when you add a folder.** Sift saves the
  rule before it scans the folder.
- `14e3c2fea` **A Move finished files rule now removes the folders it empties.** A folder that still
  contains any file stays. Undo creates the folders again and moves the files back.
- `fa6d8ba53` **Sift warns you when a move would make files visible.** You see this before you move
  files out of a hidden or restricted folder, and when you add a rule that does.
- `4ac5437f3` **`Settings > Folders` shows which folders Sift can't change files in, and why.**
- `b570cf3eb` **You can import a Stash library from a network share.** This also works with a drive
  letter that's mapped to a network share.

**Undo**

- `0c939eb32` **You can undo adding a Person or Tag to files.** Undo only removes the files you
  added at that time.
- `91648cf92` **You can undo removing files from a Site.** Each file goes back to the username it
  had.

**Swaps**

- `ffc2caadf` **Your default tunnel now covers every Swap.** Sift uses it when you start a Swap,
  join one or approve a request. You can change it in `Settings > Swaps > Tunnels`.
- `642cd581b` **You can see which files a Swap added before it lost the connection.**

**Tunnels**

- `988704c7a` **You can check which IP address a Site sees through a tunnel.** Click Check next to a
  tunnel in `Settings > Sites and Tunnels`. The check contacts api.ipify.org, an outside service,
  only through the tunnel.

**Theater and the players**

- `d6a66c2bf` **Pictures now play in Theater along with videos and GIFs.** Each picture shows for
  two seconds, or for as long as the cell's timer is set to.
- `5ace622e3` **Right-clicking an open file shows Sift's own menu.** It has the same options as the
  file's menu in Browse.
- `e6b02195f` **You can copy a frame by right-clicking the popout player.** The skip and volume keys
  no longer bring up the popout player's controls.

**Hidden and merging**

- `428863a84` **When you unhide a folder, Sift shows how many files are still hidden.** These are
  files that left the folder while it was hidden. A link opens Hidden.
- `57d5e5e0e` **The page of a Person or Site shows when Sift is still merging files into it.** Only
  admins see this.

**Starting Sift**

- `9d3ddee56` **The start screen shows how far Sift is with checking your library after an update.**
  It also shows about how long is left.

### 🪲 Fixes

**Security**

- `e9d1480a8` **Pages that only work on your home network can no longer be opened from outside it.**
  A signed-in admin could open some of them with a changed address. Sift now refuses these requests.
- `97586182e` **A media tool that starts slowly keeps its limited permissions.** On a busy computer,
  a slow start could give the tool the same permissions as Sift until Sift restarted.
- `5f5a09f94` **The speed test for tunnels no longer runs without a tunnel.** A request without a
  tunnel used your own IP address. Sift now refuses it.
- `86c3ca42d` **Sift's logs no longer include your Windows username when your user folder is in
  another location.**
- `6db06d5b2` **The proxy example in SECURITY.md now uses the port for outside connections.** If you
  copied the old example, change the port in your proxy's settings.

**Privacy**

- `679a7d664` **Hidden and restricted files stay that way when their folder is removed.** The files
  could become visible to you or your guests.
- `d9b746e90` **A folder you remove and add again stays hidden or restricted.** New files in the
  folder could be visible to guests you had restricted it from.
- `a4bd9b92a` **Typing the name of a hidden Person or Song no longer reveals that it exists.** While
  Hidden is locked, Sift treats the name as a new one.
- `759ab78df` **The file counts in Smart Search and Watermarks settings leave out hidden files.**
  They're included again while Hidden is unlocked.
- `c59cbbb09` `79eea096f` **`Settings > Folders` no longer shows hidden folders while Hidden is
  locked.** It showed the name and location of a hidden library folder. The page now tells you when
  folders are missing from the list.
- `d7d34cd2c` **App History no longer shows admins the names of a guest's own Collections.**
- `f5ce453de` **A file disappears for a guest within a second when Sift adds a Tag you restricted.**
  It could stay on the guest's screen for up to ten seconds.
- `a757b746b` **A library folder that's a whole network share now shows the share's name.** Before,
  it showed the address of the computer to everyone who could see the folder.

**Moving and deleting**

- `eefc45493` **Deleting a file with a long path now deletes it from your disk.** If the path was
  longer than 260 characters, Sift removed the file from your library but left it on the disk.
- `d75adac57` **Moving, renaming and deleting files no longer fails because Sift is using them.**
  Sift stops its own tasks for those files first, then starts the tasks again.
- `cbcefe537` **You can delete files from a folder that doesn't allow new files.**
- `eb9bbc6eb` **Undo now works for files moved by a Move finished files rule.** The rule moved them
  again shortly after. It now waits until a file changes or you click Move now.
- `dd6a1e44e` **A Move finished files rule stops retrying a file it can't move.** Sift tries three
  times, then once a day. The rule shows the reason.
- `d4c5f4a85` **A drive that stops responding no longer blocks creating, renaming or moving a
  folder.** Sift now shows an error instead of waiting forever.
- `240bc715f` **Sharing many files adds one line to App History and sends the guest one message.**
  Sharing more than 500 files also removed the guest's other unread messages.
- `15246eef9` **Remove from Sift now lists everything a file loses.** If you add the file again, it
  comes back without its Tags, People, ratings and sharing, among other things.
- `22cf02340` **Hide, Compress and Run task work with more than 500 selected files.**

**Tasks and scanning**

- `cf417d200` **Cancel all no longer cancels scheduled tasks.** Backups and update checks stopped
  running until Sift restarted.
- `dee6cb40d` **Pausing now also stops tasks that are already running.** Resume continues them where
  they stopped.
- `991c389e7` **Tasks start as soon as quiet hours begin.** They could start up to two minutes late.
- `2032d177a` **A scheduled task keeps its schedule if its last run was interrupted.**
- `aad0910a7` **The time left no longer runs short while the Smart Search models change.** Sift now
  measures the time for each frame it processes, not for each file. In a recorded run the time was
  too short in 143 of 240 readings, and is now too short in 5.
- `bf897353b` **A short task shows its time left sooner.** In a recorded run it appeared after 270
  seconds. It now appears after 190 seconds.
- `aad0910a7` **Fingerprints no longer shows a time left of several days.** It showed about 17 to 28
  days for 30,000 pictures, because Sift counted 50 files as one.
- `06774f462` **Tasks no longer fail because their file left your library.** Moving a folder of
  10,000 files out of your library left about 19,000 failed tasks.
- `42a427606` **Sift tries again when it can't open a file in time.** The file had no thumbnail
  until a later scan.
- `b60ae69a2` **One slow result no longer limits a fast drive in the benchmark.** Sift could end up
  reading a fast SSD one file at a time.
- `1531ad886` **Files that went missing before Sift read them no longer count as scanned.** Scan may
  show a few files fewer after this update.
- `1e3c9d080` **A .zip file you kept out of Photo Sets stays out when you add its folder again.**
  Sift created the Photo Set again. You can still create it yourself from the .zip file.

**Faces and Smart Search**

- `8d871ed4e` **A slow start no longer turns off facial recognition and Smart Search.** On a busy
  computer they stayed off until Sift restarted. Sift now tries again after a minute.
- `9f4dea122` **Sift uses models you download or copy in on files that were already waiting.**
- `d52f2eb85` **Changing the Smart Search models shows the same time left everywhere.** Smart Search
  settings and Tasks could show two different times.
- `7639a8054` **You can undo removing a Person from a file that no longer has a recognized face.**

**Browse, filters and search**

- `954aa4794` **The Rating filter lists each star once.** With five stars, every star was listed
  twice with some of its files under each.
- `953ecafc8` **Filter counts on a Person's page only include that Person's files.** They counted
  your whole library. The same applies to Sites, Tags and every other page with files.
- `77788b8f5` **Selecting two filters quickly now applies both.**
- `aa9d5e49c` **Browse no longer goes blank after you pin a file.**
- `646680429` **Choosing a cover for a Collection only shows that Collection's files.** It showed
  every file in your library.
- `a26c9376a` **Messages count the files that changed, not the files you selected.**
- `f437a24d1` **Duplicates shows hidden files while Hidden is unlocked.**

**History**

- `a3ecfd241` **App History keeps the entries for files in a library folder you removed.** The
  entries were missing until you cleaned up the library in Maintenance.
- `4353b2966` **Renaming a folder is now called a rename in App History.** It was listed as a move.
  Entries from before this update keep the old wording.

**Theater and the players**

- `907818c9e` **A video or picture continues when its drive reconnects.** You had to open the page
  again.
- `dc72b1dcc` **Insights no longer counts the same seconds twice when you leave a file.**

**Guests**

- `a894397dc` **A guest with no shared folders is no longer told to add one.** Only an admin can add
  folders.
- `13fb7b9fb` **Pointing at a folder shows guests how many of its files they can see.** Before, Sift
  refused the request and added it to the security log.

**Phones and small windows**

- `130fa3456` **Moving the mouse over Rating in a small window no longer rates your files by
  accident.**
- `e3b9d1484` **The filter panel no longer covers your files on a small screen.**
- `947cbb3a3` **Organize shows which cards need a larger screen.** On a phone, their Review button
  opened a page that didn't work.

**Settings and errors**

- `d4c5f4a85` **Storage limits now use the same gigabyte as file sizes.** The limits for transmuxed
  copies and free space were 7% larger than the number you set.
- `a9d657e58` **People, sharing and password changes now tell you why Sift refused them.**
- `d70d0607a` **Sift tells you when its database is damaged.** Some pages only said that something
  went wrong.

### 🗑️ Removals

**Browsing**

- `2ce9e0832` **The buttons for showing new and moved files are gone.** New files now appear
  automatically.

### Known limits

- `9d3ddee56` **The first start after this update takes two to three minutes with about 300,000
  files.** Sift checks the whole database before it updates it, as it did in 0.2.8. Later starts are
  quick.
- `b135b5121` **Sift can't move or rename a file to a path longer than 260 characters.** This works
  if long paths are turned on in Windows.
- `e2e1b0e8d` **Edit and Compress can't save a copy to a longer path on a network share or removable
  drive.**

## 0.2.8 - 2026-12-29

### 🆕 Additions and New Features

- `9ac58f56e` **You can change Performance, Backup and restore, and Maintenance from a phone.**
  They were read only there.
- `f8afb28d1` **The bottom bar stays on a phone while a Settings page is open.**
- `5a87ae7b9` **On a phone, a thumbnail shows its picture without marks.** The pinned, views, O
  counter, sharing and Hidden marks, the heart and the score are left off, and a clip's length
  stays. Favorite, rating, O counter, Share and Hide are in the viewer.
- `c8997e110` **Sift leaves five formats unread: CineForm, Dirac, v210, JPEG XL and Teletext.**
  Their decoders have known faults. A file a scan finds in one of them stays where it is and is
  listed under Skipped, and an upload goes to Quarantine.
- `36bd0f977` **A browser on another device shows where signing on network shares is set.**
- `d6c62bb78` **A guest can create a PIN and hide things even when you manage their sign-in.**
  Their username, password, sign-in codes and devices stay yours to change.
- `60fb350c6` **A guest gets a message when something is added to what's shared with them.** One
  line for each kind counts the people, tags, Collections, Photo Sets, Sites or songs, and "Show
  each" lists them. Sharing a thing still sends its own message.
- `ff531908d` **The folder picker says when it is still reading, and when Sift has no folders yet.**
  Its sheet opens immediately instead of waiting for a slow drive.
- `8ac119435` **The Detailed log counts every write that held the library too long.** Once a minute
  it says how many there were, how long together, and the longest.
- `850fd117a` **History shows the part of a task that ran before Sift was closed.** You see how long
  it ran and over how many files.
- `f96a14e4c` **A folder named in the Sharing panel is a link.** A press opens the folder in Browse.
- `22329bd8d` **The benchmark says when other programs may spoil it.** Its line in Tasks and
  Activity says from the start that it may not get enough usable readings.
- `87c85680e` **Things shared together arrive as one message.** A guest sees one message with a
  count, and "Show each" lists them.
- `06e06ee88` **You can unlock Hidden from a run's report.** The button stands beside the sentence
  that asks for it, and with no PIN yet it offers to create one.
- `bf46a1d74` **A right-click on a file now selects it, and the top of the menu shows how many files
  you're acting on.** Right-click a file in your selection to act on all of it.
- `abd42a66e` **Deleting a large folder no longer keeps you waiting.** Activity shows how far the
  delete has got and lets you cancel it. Only the files that were in the folder when you pressed
  Delete are deleted.
- `8362d1832` **You can delete the other copies in one group of duplicates.** Each group under Near
  duplicates has its own button, and it asks first.

### 🪲 Fixes

- `d79a3cbd5` **A switch to new Smart Search models now finishes by itself.** Files you import
  during the switch are described with both sets of models. Files that are gone or can't be read
  no longer hold it up.
- `1e596f034` **Tasks shows how many files are left and what starts them.** It shows queued only
  where a task is queued.
- `559ae0746` **Add tells you when Sift didn't import a file.** One message covers the batch and
  links to Quarantine. A file Sift won't take no longer counts as a failed run.
- `270efce49` **Near duplicates that only look the same are no longer called identical.** A group
  is headed by its furthest match.
- `5a87ae7b9` **On a phone, one tap opens a thumbnail.** A thumbnail's hover look, its hover
  preview and the marks that wait for a pointer no longer answer to a finger.
- `db8ce18a2` **On a phone, the Sharing sheet has the same Share and Restrict buttons as on a
  computer.**
- `394e72dd9` **Deleting GPU support asks first.**
- `1b9f49587` **A guest can ask for a swap from outside your home network.** Asking and
  withdrawing work there. Starting and approving a swap stay on your home network.
- `48d8721f3` **One video's or GIF's own menu offers Open in Theater.**
- `e362fa3c8` **A task no longer waits for a file Sift can't read.** The run ends with the reason,
  and the file's page shows why Sift hasn't looked for faces.
- `cfd677517` **A guest isn't shown the Confirmations settings.** They cover what only an admin
  does.
- `52a9c17fb` **History names a file you hid by its name on disk.** A file with no title that was
  renamed on disk appeared under the name it was imported under when you hid it alone.
- `a46d56968` **Deleting other copies keeps the file the question named.** If the library changed
  while the question was open, Sift could keep a different copy.
- `4629f4f31` **Sift no longer deletes copies when the file to keep is missing.** The group is left
  alone until that file is back on the disk.
- `413acaf8d` **A file you marked to keep stays marked.** Answering another group, or any change to
  the library, no longer resets the choice under Near duplicates.
- `c0d27271d` **Canceling a large delete no longer leaves files in Sift that are already gone from
  the disk.** The canceled row shows how many files went and how many are left. Press Try again
  for the rest.
- `a546f4306` **One press opens a folder in the folder picker.** The folder you're in is the one
  Sift takes, wherever you choose a folder.
- `cf5719395` **`Settings > Folders` shows every library folder at once.** There is no Show more to
  press.
- `b8828cff4` **Yes on a person's faces offers Undo in its toast.** The toast says how many faces
  are theirs now, and Undo puts them back under Needs your input. For more than 200 faces, Undo is
  in History once the task ends.
- `0afdadb7f` **A notice no longer covers the page's controls.** News such as new Smart Search
  models now has a line of its own at the top, and the page moves down for it.
- `d3b8df725` **The audio player stays on the screen in Theater.** After leaving full screen it
  could open below the window's edge, where it couldn't be pressed.
- `ba57f6cd5` **Repeat all no longer skips a file after Randomize.** The run carries on with the
  next file of the list, and the last file of a list is always reached.
- `ca04df2e2` **After Undo on a History line you see what was undone.** A toast shows the undone
  line, in App History, on every History tab and in a file's own history.
- `3a445a313` **Sift says once that it couldn't measure a folder's storage.** It keeps trying
  quietly, and tells you again only for a new reason, a new folder there, or when it succeeds.
- `ca51fb44c` **A task set to run as files are imported no longer says it runs only when you press
  Run now.** That sentence now shows only on tasks set to run when you press.
- `241bd326d` **Each pass over the faces is its own line in History.** Undo all takes back that pass
  and no other.
- `efc8449dc` **Switching the recognition model now says which names it did not give again.**
  History has one line a person, and Undo puts the names back. A named face removed because its
  stored picture was missing is said too.
- `ccc86dca9` **Undo works on faces of a person you've since merged into somebody else.** The merge
  dialog also counts every face that moves, not only confirmed ones.
- `31a3b96a2` **Sift closes a media tool's pipe when it stops the tool early.** It could stay open
  for a while when Sift stopped reading a tool's output partway.
- `2c0f99baa` **If part of Sift's own page doesn't load, Sift now says so instead of staying
  blank.** Try again loads the page again.
- `97927184a` **Sift works out the questions about folders faster on a large library.** It no longer
  reads a folder's whole list of files to show the first few that don't match: on a made-up library
  of 60,000 files that read took 0.7 seconds instead of 1.3.
- `930bc7c1f` **A message about a sign-in from outside, a used invite link or a shared library opens
  its page again.** Pressing one did nothing before.
- `a8dcdcf11` **Adding a folder that's already in Sift says so.** It names the library folder, where
  it used to say folders can't sit inside one another.
- `45f74698e` **Browse says how many files are importing only when it knows.** A large import reads
  Importing files, where it said 50 files however many were left.
- `6bcf132bd` **A Browse tab left open notices when a folder is added in another tab.** It used to
  say Sift has no folders yet until you reloaded it.
- `80db19bd2` **Sift's first start on a new library no longer waits for PowerShell to name your
  graphics card.** On one computer, reading the card went from about 0.8 seconds to 5 milliseconds.
- `f6fe80682` **Saving a Theater layout answers with the layout as it was kept.** An old filter
  spelling is no longer handed back.
- `3d7668ed1` **Organize no longer says a folder has no faces when nothing has looked.** It now says
  when face recognition is turned off, or when some of the folder's files are still to be looked at.
- `6229ab0c6` **Sift keeps answering while many helper programs end at once.** Putting back the
  files they wrote no longer holds up every screen.
- `249a43515` **Show each on a long run says its deleted files are among the newest.** The line
  keeps a run's newest files, so it no longer reads as a count for the whole run.
- `ea33cab96` **The History of a large Collection, Photo Set or song looks up fewer names.** Only
  the files a line or its list names are read by name.
- `976afb545` **A username with no name is called a username in History.** It read "an unnamed
  thing" before.
- `0f297c951` **One quick file no longer throws off Time left.** The other kinds of task keep
  the times fitted to the run.
- `19d6ddbf3` **A delete no longer blames another program for a file Sift has open.** The message
  and the Activity line say Sift has it open, for a task or a player.
- `4108274a2` **A second scan of a folder starts as soon as the first one ends.** It looked every 15
  seconds before.
- `a17e04a2a` **Run now on Scan starts a scan that was waiting for quiet hours.** The press skipped
  that folder before.
- `3a80e8a32` **Sift opens even when a file you dragged out of it is still open in another
  program.** Clearing last time's copies could fail and stop the window from appearing.
- `b74cbb9e0` **The sidebar stays still when the eco mode leaf appears.** In a short window the rows
  under it used to drop.
- `bbeec399e` **A ZIP file whose pictures are all in your locked Hidden is reported as not found
  when you create Photo Sets.** It used to say the file had no photos.
- `6e0331c74` **Cancel all no longer marks a finished scan as canceled.** Only tasks with work left
  are stopped.
- `f05248b75` **A video keeps playing when its repaired copy can't be opened.** Sift plays the
  original instead of saying it couldn't find the file.
- `6cabffa4a` **Every finished task is on the record.** One that ended while its run was being saved
  was left out before.
- `eb932cd10` **Files under a folder such as ~archive are scanned when they change.** Undo of
  removed copies scans them too.
- `373e27d14` **The Choose press in Change location says its own word to a screen reader.** Its
  field's name follows.
- `442a9b2d0` **Long lists of requests and swaps open further with fewer reads.** Each press reads
  the list once, as far as it opens.
- `87ddce83e` **A list you opened stays open when something changes.** This covers files waiting
  from Stash, copies that stayed, and what a group of guests was given.
- `082174ed9` **A swap says why a saved filter offers no files when one of its values is too long.**
  It names the filter and the most a value can hold.
- `5d2c0d5c6` **A folder setting with no folder chosen is read whole in a narrow window.** The press
  moves to its own line where there's no room.
- `dd54a754e` **A shared Collection says it is shared everywhere Sift reads it.**
- `3c53dae49` **A Site shared through its network is shown as shared.** The Sharing panel no longer
  says that share has no effect, and Sharing status counts the Site.
- `70f14e428` **Changing a library folder's location no longer waits forever on a drive that never
  answers.** Importing a folder of faces by its path gives up the same way.
- `3c4143272` **A task whose file couldn't be read waits before it tries again.** Three tries no
  longer fall inside the same second of trouble.
- `0a0627f3a` **One interrupted read no longer marks a file's pictures as failed.** Sift looks at
  the file a second time first.
- `7b0b161eb` **A screen keeps updating after one of its reads never answers.** It waits two
  minutes, then reads again.
- `9d5fd8c28` **The player's Keep on top window opens at the size you left it.** On a scaled display
  it grew a little and moved left each time.
- `c7a3e53f3` **The notice after a library repair says who must sign in again.** That's anyone who
  signed in after the damage was found.
- `8ae8059e9` **The installer's last page is right after an update.** It said Sift would ask where
  to keep your library, which only a first install does.
- `90b1ff725` **On Maintenance, Tab reaches a row's button before "More about this".**
- `081b0482c` **Counts nobody uses no longer take up room in the database.** After a week unasked, a
  count is set aside, and it's built again when needed.
- `e3b91e99c` **A file you put on something a guest may not see leaves that guest's screen
  immediately.** It could stay drawn for up to ten seconds, though the guest could no longer open
  it.
- `588796026` **A recording of a slow page shows how much of the CPU the system itself used.** It
  also no longer blames other programs when memory is almost full.
- `efab28170` **Library tasks and Other tasks in Activity look alike.** The headings under Library
  tasks have the same room and line.
- `8df8c0ef0` **History no longer says Sift moved a folder that you renamed yourself.** It says Sift
  found the folder moved or renamed outside Sift.
- `82945a0e2` **A slow disk no longer holds up everything Sift shows.** Sift looked at one of its
  own files for every answer, and a disk that was slow to reply stopped them all.
- `136baf14c` **A recap's cards stand in the middle of the page on a wide window.**
- `d9215c12f` **The move to new Smart Search models counts up while the page is open.** It showed
  the same count until you loaded the page again.
- `3a0448236` **Organize shows a feature's questions as soon as you turn the feature on.** An open
  page kept saying "Nothing in Organize has that name".
- `e47308eba` **A long folder in Settings is shown whole.** The backup folder and the place for a
  new library no longer lose their start.
- `bfc8c1bc5` **Tasks no longer all read one drive at once just after Sift starts.** Each drive's
  measured limit is in place before the first task.
- `0b87bd742` **A folder you move to a place of its own is scanned ahead of background work.**
- `00be66ea3` **Saving a filter that is past the limit is refused, with the reason.** A search holds
  at most 32 filters, and a value at most 200 characters.
- `37b1ccb97` **A name that's already taken is said in one sentence.** It says a file or folder with
  that name is there, and what to do.
- `5919910f8` **A page opened from a cut or changed address says why it shows no files.**
- `c0faad691` **On a phone, the number of failed sign-ins stands beside its name.** It used to stand
  alone under the warning.
- `ecf79390c` **Insights counts fingerprints made during other work.** Files fingerprinted by an
  import or a task you start are now included. Days already added up keep their figure.
- `4a8525ecf` **A merge says how many files the kept one gained.** The line in History counted the
  wrong files.
- `be04c7167` **The report of a face folder import says what each count is of.** It names the
  folders it skipped, and reads a folder again if it gave no usable photo.
- `30baf0ab3` **Messages about hidden files now say Hidden.** Some still called it the vault.
- `4129ba22a` **The mini player's messages are no longer covered by its buttons.** A file Sift can't
  reach now says so on its own, with nothing drawn over it.
- `9cc53e2be` **A swap no longer sends a file again because your library folder stopped answering.**
  Sift keeps what it received, and the next swap with the same device adds the file.
- `d508ad848` **Files Sift writes into a folder that links to a network share are no longer hidden
  from others.** Sift now follows the link before it writes.
- `dd6b96dea` **No on a person's card under People can be undone from its toast.** A long No says it
  has started and offers no Undo yet.
- `90b8e9e53` **Deleting a person holds up other changes less on a large library.** Sift looks for
  the faces to put back before it starts saving.
- `349a26b52` **Going back while adding a rule for moving files returns to the folder you chose.**
  Before, Next could take a different folder as the one to move files from. The button is now called
  Back to the original folder.
- `888d82ae9` **Sift says why a filter can't be saved when you already have 200.** The message now
  tells you to delete one first, instead of asking you to try again.
- `874c3c5f0` **On a phone, you can press a dialog opened from the Filter panel again.** Naming or
  renaming a saved filter opened its dialog under the panel, so you couldn't reach Save. Dialogs,
  menus and tips now always open over the sheet they came from.
- `f9865dd60` **On a phone, the buttons of a form in a sheet stay above the keyboard.** Save PIN no
  longer waits under the part you can see.
- `ac6a10057` **On a phone, the links to each section of Stats are tall enough to press.**
- `6c6760c92` **On a phone, every step of a swap can be read and pressed.** Names in an offer are
  whole, and ticking a group no longer takes a precise press.
- `020c9b13e` **A canceled task's row in Activity says what it had done.** A canceled delete, for
  example, says how many files went and how many were left.
- `453c5ddeb` **Deleting duplicates says when the file to keep is missing from your disk.** The page
  names the file, says nothing in its group was deleted, and says what to do next.

## 0.2.7 - 2026-12-27

### ✨ Changes & Performance Improvements

**Large changes**

- `71b387972` **Sift asks far fewer questions about faces.** A face at least 40% alike is named
  without a question when its file is already filed for that person, and from 50% alike for
  someone with ten or more pictures whom nobody else looks like. On a copy of a library of
  236,000 files the questions from a match fell from 17,313 to 2,087 (88% fewer).
- `e1ff4c47d` **A group of unnamed faces at least 50% alike to one of your people is named
  without a question.** History says how many faces Sift named, with Undo.
- `d64d16cf9` **Naming a group names every face in it.** The faces you pressed are confirmed and
  the rest are recognized.
- `fb98f246c` **The Disagreements tab is gone from Organize.** A folder no longer turns a face
  Sift recognizes into a question.
- `89fcf1696` **A face has a name or it doesn't.** Recognized and Confirmed are one state on
  screen, shown as N faces recognized as a person, and nothing asks you to confirm a name Sift
  gave. Pick the faces that are wrong and press Not and the person's name.
- `f5b6a5110` **`Organize > Faces` has three tabs: Needs your input, Unnamed faces and People.**
  Discarded groups and small groups are buttons on Unnamed faces, and Organize counts only the
  questions as waiting for you.
- `68c6c0e2e` **A question about faces says why Sift asks.** For example, 12 look like the
  person, 5 are from a named group and 3 had a match undone.
- `8a95f7fa1` **Scanning a file again keeps the names on its faces.** A name you gave stays. Where
  Sift is no longer sure of a name it gave, the face becomes a question and History says so,
  with Undo.
- `b39375705` **Sift asks again about a face it named once the face no longer looks enough like
  the person.** The face becomes a question under Needs your input, and History says so on one
  line for each person, with Undo. It stays a question until you answer it.
- `b555e4c8a` **`Organize > Folders` has a new list, Filed, but showing other people.** It
  holds the files Sift added to a person from a folder where every face is named as someone
  else. One Yes takes the person off all of them, or answer a folder at a time, and No keeps
  the person on the files.
- `ea705fd8e` **A person's History is whole, a page at a time, with a search box.** It reads
  newest first and stopped at 50 lines before. A run over many files is one line that opens to
  its files, and a file's own History has no limit either.
- `1667cfad6` **Deleting a person or a Site no longer holds up other saves.** For a Site on 38,968
  files, the delete answers in 0.3 seconds and the Site is gone immediately, while its files come
  off it in the background. The slowest other save beside it took 0.8 seconds, where one waited 94.
- `1667cfad6` **Deleting 300 files went from 62.6 seconds to 7.5 (88% less).** Deleting 20 files
  went from 6.0 seconds to 0.8 (86% less).
- `1667cfad6` **A deleted file's waiting tasks are removed with the file.** They used to fail one by
  one after it.
- `a5d7a0086` **Sift asks whether two people who look alike are the same person.** The question is
  in `Organize > Faces`, under Needs your input, for two people at least 55% alike. Yes makes them
  one person and No is remembered, so Sift doesn't ask about the pair again.
- `0b7f56d32` **A question about faces says whom else the faces look like.** A card for one person
  reads Also looks like and the other person's name.
- `6e76f97ac` **On a phone, Back closes the sheet in front of you and every menu, question and
  panel is a sheet from the foot of the screen.** A sheet has a handle to drag, a title and a
  Close, and a row with an arrow opens inside the same sheet. Pulling down at the top of a list no
  longer reloads Sift.
- `413fdbb3f` **Words are larger and every press is big enough for a finger on a phone.** The
  whole row of a setting turns its switch, and "More about this" is a press at the row's end that
  opens a sheet. A wide window is unchanged by any of the phone work in this release.
- `aa9774613` **Each screen on a phone has its own top bar.** Browse shows a Search field with
  Filter and Add, typing in Search offers filters you can press, and Library and More start at the
  top with no bar. Messages is the first row of More with its count on the More tab, and you open
  or lock Hidden from its row in Library.
- `a65ecade7` **A wall on a phone scrolls on without turning pages, and the filters you chose are
  written above it.** Filter and sort is a sheet with one row for each filter that says what is
  chosen, and you can pin a filter to the top. Press the position line to go to a position, or
  drag the handle on the right edge.
- `6285c1865` **A file on a phone follows your finger.** Drag up or down for the next or previous
  file, swipe right to close it and swipe left for Info. Pinch or double tap to zoom a picture,
  and tap once to hide everything but the picture.
- `2efbfdfab` **A picture fills the screen on a phone and keeps its controls in one row under
  it.** The presses under a file are named (Favorite, Rate, Share, Add to, Info, More), the file's
  place in its wall is beside its name, and pressing the name copies it. A video's controls sit
  over the video and fade, and a double tap on its left or right third skips ten seconds.
- `11d250979` **People and Tags are rows with whole names on a phone, and Library leads with what
  you viewed last.** People and Tags have letters down the edge to jump by, Tags are grouped by
  category, and a person's files start near the top of the page. Library's rows show how many of
  each there are, in the order you gave the rail.
- `6cc437161` **A phone held sideways keeps the phone's layout.** The bars are shorter, a wall
  shows two rows of pictures, and a file takes the whole screen. Swap mode folds to one bar while
  you pick, and Sharing is one row for each guest and group.

**Speed**

- `1667cfad6` **History opens sooner while Hidden is locked and holds many files.** Its first page
  went from 1,979 ms to 764 ms (61% less), and a page of people alone from 1,051 ms to 231 ms (78%
  less).
- `1667cfad6` **The filter panel under Image loads in 57% less time for an admin.** On 312,000
  files, its 8 pages went from 1.7 seconds to 0.7.
- `7052bb71f` **Folders to review sends 98% less for a page.** On a library with 305 folders to
  review, a page went from 4.6 MB to 88 KB, and a folder's files that don't match open 5, then 10,
  20 and 40 at a time.
- `c59c8cd2d` **Not and a person's name over every face in a tab answers immediately and runs
  as a task.** For a person with 6,104 named faces the press went from 147 seconds to 0.6, and
  the task finished in 34. Its line in History is written as it goes, so a run that stops half
  way can still be undone, and No to all of a person's suggested faces works the same way.
- `346292bbf` **Undo of a No over a person's faces went from 72 seconds to 6 (91% less).** On
  the same 6,104 faces, every name came back.
- `ac0a4c7ec` **Yes or No over many files in Filed, but showing other people runs as a task.**
  For a person on 2,743 such files the press went from 9.4 seconds to 0.2, and the task
  finished in 10.

**Tasks**

- `1667cfad6` **A task you start yourself goes ahead of background work.** It takes the next free
  worker, and its own files don't hold up the next task you start.
- `1667cfad6` **Time left says "Under a minute" for every task.** Generate used to show nothing in
  its last minute.
- `1667cfad6` **Tasks says when a benchmark is running.**

**Lists**

- `1667cfad6` **"Show more" adds more rows with each press.** It adds 5, then 10, 20 and 40, so 382
  rows open in 7 presses where they took 76.

**Logs**

- `1667cfad6` **A megabyte in a log is 1,000,000 bytes, as on every screen.** Maximum log size
  counts the same way, so a log at its limit is 4.6% smaller.
- `b73479b82` **The Logs tab opens on the log.** Record something slow is under it, and the
  log's settings are last, under Log settings.
- `aa369bdf6` **Logs opens on the newest line.** Older lines are below it, Refresh keeps your
  place when you've scrolled down, and a fault's Open the log link shows its line on a phone too.

### 🆕 Additions and New Features

**Users and sharing**

- `4323c93e4` **A guest's menu in `Settings > Users` has Add to group.** Tick the groups the guest is
  in, clear one to remove them from it, or type a name to create a group.
- `d945b62ef` **The sharing dialog lists Groups and Guests under their own headings.**

**Filters**

- `a9840ec05` **The Filter button's outline lights up while any filter is on, and the filters bar can
  be pinned.** Unpinned, the bar shows while the panel is open. The saved filter in force is marked
  in the saved filters list.
- `3089d6d29` **Renaming a saved filter opens a dialog.** A name you already use is refused with
  the reason.

**Files**

- `071dbb97b` **Play on a selection has an arrow that holds Open in Theater.** Right-clicking a
  selection shows Open in Theater directly below Play.

**Errors**

- `bab3d8345` **When something goes wrong inside Sift, many screens now show a reference.** An
  admin can press Open the log to go straight to its line.
- `e8a7b845f` **The reference also shows when People, Sites, Tags, Collections, Photo Sets, Music
  or a Collection can't load because of a fault in Sift.** The same goes for a list inside
  another page.
- `20cab6370` **A fault Sift answers itself now says why on its line in the log.** The reason is
  never shown on the page, and home folder names are left out of it.
- `cd52e9622` **A press that fails because of a fault in Sift gives the reference in its
  message.** An admin gets Open the log there too.
- `386625b1e` **A failed change on People, Sites, Tags, Collections, Photo Sets or Music now
  gives the reference to look up in the log.**
- `c36e432e3` **When something is only partly done, the message also gives the reference of
  what went wrong.**

**Merging and deleting**

- `1667cfad6` **A merge can show each file it moves.** Press Show each beside the count to read
  the names a few at a time.
- `1667cfad6` **The delete sheet shows how many files are in a folder Sift can't change.** Move and
  Rename are no longer offered for a file in such a folder.
- `1667cfad6` **Deleting an empty folder is written in History.**

**Swaps**

- `1667cfad6` **A swap that ends with nothing sent says why.** It names the other person's Sift
  that couldn't be reached, or your tunnel that couldn't carry the swap, in the task, in History
  and on the receipt.
- `1667cfad6` **After you end a swap, each side says what it's still adding.**
- `1667cfad6` **A swap's room line gives three figures.** It shows what the files need, what Sift
  always leaves free and what the disk has free.
- `ed56cef12` **History and a message say when a swap is waiting for a new token.** Each names
  the other device and opens the swap. History also says whether the swap kept its port.

### 🪲 Fixes

**Security**

- `1667cfad6` **A username or a password with a line break is refused.** That holds wherever one
  is set, and accounts created before the rule still sign in.
- `1667cfad6` **Sign-in finds a username typed with a space before or after it.**

**Privacy**

- `1667cfad6` **A computer named with an ordinary word is hidden in logs where a computer's name
  stands.** A name with a digit or a hyphen is hidden everywhere, as before.

**Swaps**

- `1667cfad6` **Start and Join refuse when this device's key won't open.** Sift says to reset the
  device id, and no longer ends the swap as a lost connection.
- `1667cfad6` **A saved filter with more than 32 filters says why it offers no files.**
- `1667cfad6` **A swap says how many files it couldn't compare for want of a fingerprint.**
- `e3bdc41eb` **A swap that loses its connection gives one new token to send.** A second
  token could replace the one you had just sent. If a token you paste can't reach the other
  person's Sift, you see that in about 10 seconds, where it took 80.
- `88b87fa5b` **A swap that loses its connection can be rejoined for a day, where it ended after
  an hour.** The Swaps page said a day, and the swap ended as lost one hour after its last file.
- `6797c7227` **The day to rejoin a swap counts from the moment it was cut off.** It counted
  from the swap's start, so a long swap cut late had almost no time left. No swap waits past 7
  days.
- `1c51b29dd` **One failed renewal of the tunnel's port no longer ends a swap's hosting.** Sift
  asks again 9 times, 5 seconds apart, before it gives the port up. When it hosts again it asks
  for the same port, so the token you sent keeps working if the provider gives it back.
- `2a19935ac` **A cut-off swap shows a new token after 5 minutes, where it took 1.** The other
  person's Sift asks for it 30 seconds later and keeps trying the old address for as long as
  the swap can be rejoined, where it stopped after 8 tries.
- `25665e841` **A cut-off swap says that Sift is still trying.** It said Sift tries a few times.

**Tasks and Activity**

- `1667cfad6` **Paused reads the same on every task row.** `Settings > Tasks and Activity`, Activity
  and the rows on other screens take it from one answer, and a paused row shows no time.
- `1667cfad6` **Task rows agree with the queue after a stop and a start.** Scan and Generate no
  longer say "Last run canceled" when nobody canceled, and Scan isn't "Up to date" while its check
  for changes still waits.
- `1667cfad6` **Generate shows a time from about two and a half minutes into an import.** It said
  "Measuring." until the last few files.
- `1667cfad6` **A scan of a folder Sift has read before leaves the other rows' times alone.**
- `1667cfad6` **Run now on Scan covers a library folder that's being scanned.** One more scan of
  that folder follows the running one.
- `1667cfad6` **Files queued counts each file once.** It counted a file again for every task
  waiting on it.
- `1667cfad6` **A benchmark level whose files failed says "Not measured".** It showed 0.00 files a
  second.

**Library and scanning**

- `1667cfad6` **The first folder you add from Browse is scanned by itself.** Sift said its files
  would appear after the benchmark, then waited for you to press Scan now.
- `1667cfad6` **A folder Windows won't let Sift read is refused when you choose it.** A folder
  that's gone says so, with the system's reason.
- `1667cfad6` **A linked or mapped folder shows under the path you followed.**
- `1667cfad6` **Files gone from the disk are marked missing once.** Their tasks used to fail again
  at every run.
- `1667cfad6` **Files whose fingerprint couldn't be read are offered again.** Only a file the
  decoder refuses twice is written off, and Try again covers them.
- `1667cfad6` **Deleting a folder goes on past a file the disk keeps.** Sift then says how many
  files stayed, where the whole delete used to fail.
- `1667cfad6` **Moving a folder waits up to 5 seconds for a file that's briefly held open.**
- `1667cfad6` **A list no longer stops at 200 rows.** That was five lists, among them past swaps
  and the known people in `Settings > Faces`.

**Search**

- `1667cfad6` **A size typed in the search box counts in thousands, as every screen does.** So 5gb
  means 5 GB as Sift shows it, and the size counts in the filter panel refill after the first
  start.

**Faces**

- `17d8a6875` **Undo all on a line of recognized faces leaves older names in place.** Undoing
  what Sift learned cleared the name from every face it learned from. It now removes those
  faces from the reference pictures and clears no name.
- `17d8a6875` **Sift matches faces to People one pass at a time.** Several passes ran together
  when many decisions were undone. Undo all now starts one pass, after the last decision.
- `17d8a6875` **A face whose name you undid stays under Needs your input.** A later pass could
  stop asking about it.

- `77be4979f` **Switching the face model keeps the names you gave.** A name given through a
  group was cleared with the names Sift gave.
- `395d99ea6` **A person's faces screen reaches every face.** It stopped at 5,000, so a person
  with more had faces no page could show. Its first page is also 41% quicker on a person with
  8,388 faces (157 ms to 92 ms).
- `a56a49d44` **A named face that a new scan doesn't find again leaves a line in History.** The
  name used to go without one.
- `e808875bc` **The count beside a person in `Settings > Faces` is named Faces learned from.**
  Its help says what the count holds.
- `eb39b944b` **A folder Sift files by its faces no longer names a file that shows only other
  people.**
- `efb8e270c` **A group is offered to someone from 45% alike, up from 35%.** Under that line
  about one offer in ten was right.
- `fc2ab1a6b` **Undo of a naming also removes a person you created by typing a new name
  there.** The person stays when anything else is filed for them, and you're told which
  happened.
- `09cdd1d46` **Add as person on a username is one step, and its Undo removes the person it
  created.** The person stays while anything else is kept for them, and the message names what,
  such as a rating, a share or reference pictures.
- `b27e0399c` **A new name that names no face creates nobody.**
- `9ec92c043` **A person created by typing a new name while naming faces receives the facial
  fingerprints a file held under that name.**
- `cdbeb6a34` **A person's card under filed folders counts each file once.** A folder and its own
  subfolder on one card counted the subfolder's files twice.
- `1667cfad6` **A stash-box that's turned off isn't asked for starter pictures.** People linked
  only to it leave the count in `Settings > Faces`.
- `1667cfad6` **Folders named Holiday, Vacation, Family, Friends or Work are never suggested as a
  person.**
- `1667cfad6` **Settings no longer says "Running on the Automatic".** It says the CPU, or Automatic
  with the device it settled on.

**Theater**

- `1667cfad6` **Theater keeps its cells after a reload.** A cell you left empty stays empty, and a
  second reload keeps the place each video had reached.
- `1667cfad6` **"Open in Theater" deals the videos in the order you picked.**
- `367f1a299` **In Theater, resting on Choose layout and then clicking it no longer shuts the list.**

**Organize**

- `dddb4be40` **Folders to review loads on a library with very large folders.** It failed whenever
  one page held more than 32,766 files that don't match their folder, and one folder alone had 60,289.
- `facc3edc3` **A list under Organize that can't be read says so once.** Exact duplicates,
  Duplicates, Quarantine and Skipped showed two lines, and a Duplicates list that failed could
  read as nothing to review.

**Logs**

- `8f7b30d2a` **Logs shows errors that carry a long traceback at Error level.** A line over 4,000
  characters was dropped by every level and search filter, so the failures with the most detail
  were the ones missing.

**Signing in and starting**

- `a13a1e064` **If Sift stops answering while a page is opening, the page now tries again by
  itself and then says so, instead of staying blank.** Try again is under the message.
- `97d75f690` **A late answer no longer sends a new sign-in back to the sign-in screen.**
- `d99d8b942` **Signing in or giving your password again in one tab no longer sends another tab
  to the sign-in screen or refuses what you were saving there.**
- `b9a3719ee` **When you sign in again in one tab, your other tabs shut Hidden as soon as they
  next reach Sift.** They showed it open before.

**Other**

- `186ce33e5` **On a phone, holding a finger on a picture or a video no longer opens the
  browser's own menu.** That menu offered to download or share the file, Hidden files included.
- `749a2f3e7` **On a phone, pulling down at the top of a list no longer reloads Sift.**
- `4da345cd0` **On a phone, the tab bar no longer ends up below the screen.**
- `0610491c9` **On a phone, the docked player stands clear of the pager.**
- `d5e8a25eb` **On a narrow phone, the bar under a file fits the screen.**
- `1e2c0cf82` **User Management in the Sharing panel closes the panel on the way.** Sift asks first
  when you have sharing changes you haven't applied.
- `1667cfad6` **The first tour waits until you've answered the models' offer.**
- `fd10fb916` **The selection bar stays whole at every width.** It no longer scrolls or cuts
  Remove off, and Play and Add to look alike.
- `12c812081` **On a phone the selection bar drops the size whole, never half of the count.**
- `02e6a0336` **The sharing dialog's list stays clear of the note under it, and its scroll bar
  no longer covers Restrict.**
- `8bc8be156` **A scrolling list no longer shifts a few pixels when you drag a selection past
  its end.**
- `4be64ec99` **The reference in an error message no longer breaks across two lines.** It can
  be read and copied whole.
- `1d2b00e69` **A menu keeps its regular width when a row has a long note.** The note wraps.
- `c521c599f` **Every filter column opens on five rows before Show 5 more.** How many you chose is
  said above the column's heading, centred.
- `f523174f9` **A sidebar row you drag now always lands when you let go over the sidebar.** The
  outline also goes out when the pointer leaves the sidebar.
- `1667cfad6` **Other minor UI improvements.**

### Known limits

- Deleting many files still has a few slow saves: 10 of 1,545 took over 100 ms, the longest 380 ms.
- While Hidden is locked and holds many files, the last pages of History take about 1.5 s.
- Generate says "Measuring." for about the first two and a half minutes of an import, and for the
  whole of a shorter one. Sift holds the time back for 120 seconds after its first figure.
- Pause on Generate also holds the steps that create only fingerprints.

## 0.2.6 - 2026-12-27

### ✨ Changes & Performance Improvements

**Speed**

- `d283b84cc` **Smart Search takes 96% less time on a computer short of memory.** Measured on
  500,000 and on 2,000,000 pictures and video frames, with the same first 100 results.
- `d7cbb8d25` **Results sorted by Similarity appear sooner.** An admin's page over 60,085 matches
  went from 734 ms to 511 ms (30% less), and a guest's over 19,109 from 1,838 ms to 277 ms (85%
  less).
- `5a92cce45` **Typing in a filter column finds names sooner.** On 312,057 files, a search of
  Collections under Image went from 374 ms to 1.5 ms (over 99% less), and of Usernames from 430 ms
  to 126 ms (71% less).
- `ec31fd60f` **The filter panel loads its later pages sooner under a filter.** On 312,000 files,
  its fifth page went from 1.4 seconds to 0.29 under Image (80% less), and from 1.4 seconds to 0.06
  under No tags (96% less). 0.2.5 listed the fifth page as a known limit.
- `55354ed82` **A folder's Properties no longer read every file under the folder.** On 312,000 files
  that's about 2,600 steps in the database, down from about 4.1 million (over 99% fewer).
- `4bc18d889` **Recaps open in about 57% less time after you hide something.** That's the first time
  you open them, and the figures are the same.
- `5fb2b7d1d` **Recaps open sooner right after you hide a whole library folder.** With 208,000 files
  in the folder, they went from 2.2 seconds to 0.9 (58% less). The first time after Sift starts can
  still take about 2 seconds.
- `4d34776c4` **Sift no longer stalls while a scan works out which folders were renamed.** With 900
  renamed folders, Sift's slowest answer during that step went from 1.5 seconds to under 0.1 (96%
  less).
- `059e48bbe` **History opens sooner.** On a quiet computer its read went from 633 ms to 400 ms (37%
  less), and with eight tasks running from 1,263 ms to 860 ms (32% less). One person's History went
  from 291 ms to 128 ms (56% less).

**Large changes**

- `e9b4fa653` **Giving a large Site a parent no longer holds up other saves.** For a Site of 38,928
  files, the save went from 44 seconds to 55 ms (over 99% less). Moving a Username or a folder works
  the same way.
- `b3a4be2cc` **Renaming a large folder went from 9.9 seconds to about 60 ms (99% less).** That was
  a folder of 4,962 files in a library of 100,000.
- `fb164c85b` **Merging two Sites holds up other saves for about half a second.** The longest wait
  went from 20.7 seconds to 524 ms (97% less).
- `3de491276` **A change to a Site, person, Username or tag no longer waits for search.** It took 33
  seconds on a Site of 38,928 files. Search now catches up in the background.
- `bca547ca8` **Files you show again come back sooner.** A person with 15,688 files went from over 3
  minutes to about 1 second (over 99% less).
- `8dfda966e` **Saving a change to 1,000 files went from 626 ms to 207 ms (67% less).** That was
  measured in a library with five guests.
- `a8a4fed8e` **Hiding or showing a folder of many files takes about a second.** The counts catch up
  after it.
- `395a0b544` **Hiding a large library folder writes each file once.** For a folder of about 208,000
  files, the hide went from 992 ms to 809 ms (18% less).
- `81fcfab16` **Moving a large Site or folder out of one shared with guests no longer holds Sift
  up.** For 38,928 files and five guests, the move answers in 2.0 seconds where it took 15.9 (88%
  less), and other saves no longer wait behind it. The guests lose the files before the move is
  confirmed.
- `88d96ffad` **A guest's open screens empty within half a second of a large move out of a shared
  Site.** After 39,550 files were moved away from a guest with five screens open, two screens still
  showed them 4 to 6 seconds later and their filter panel took 58 seconds to load. The screens now
  empty within 0.4 seconds, and the panel loads in about 1 (98% less).
- `a1d586228` **Merging two people or Sites no longer stops other saves when the one merged away has
  a long History.** With 1,500 History entries on it, every other save waited 32 to 35 seconds, and
  that wait is gone. For two people on 10,000 files each, the longest wait fell from about 1.5
  seconds to under 0.4, which 0.2.5 listed as a known limit.

**Scanning and tasks**

- `several commits` **A drive or share that stops answering no longer holds up other work.** Tasks
  that read it wait and continue when it answers again. No file is marked missing for it.
- `1bb3fdfa1` **A scan you start goes ahead of other work.** It used to wait behind a scan already
  running and behind files queued earlier.
- `312acb526` **At a start, Sift looks for changed files before it runs other tasks.** The check
  used to wait for every task already queued.
- `6431ba74f` **A file you moved is recognized without being read again.** Sift does this only when
  one file alone matches its name, size and age.
- `c9078b852` **Recording moved files takes 41 to 45% less time in the database.** A page of moved
  files is written in one go, with 39 to 46% fewer writes.
- `387e67016` **Time left is closer to the real finish.** On a recorded 11-hour task, it held the
  real finish in 71% of minutes, up from 30%.
- `64011e032` **Copies created for playback are deleted after 7 days without a play.** The file in
  your library is never changed.

**History**

- `several commits` **History shows who did what, by name.** Each name is a link. Several files are
  a count that opens to the list.
- `173020395` **Files you rename or move are in App History.** Until now, only the file's own
  History had them.
- `f4ee50495` **A task's line says what it did, or that it failed.** It used to read the same either
  way.

**People and guests**

- `e93a0e244` **Removing a person from a file also clears their name from the faces in it.** Sift
  asks first, and you can undo it. Before, the faces kept the name and the person could come back.
- `15c6fcc74` **Guests aren't limited to 200 Collections anymore.** They can create any number.
- `e3872d665` **Discarding groups of faces always asks first, and one Undo restores them all.** The
  right-click menu and the selection bar used to discard without asking, with no Undo.

**Settings and wording**

- `bd7032205` **Every Settings page is one centered column, with each control on the right of its
  words.** Every section opens at the same size, so the list of sections stays where it is. Tasks
  and Activity uses the whole width for its tables.
- `several commits` **Things have the same name on every screen.** Help now says what each setting
  does and why you'd use it.
- `several commits` **Messages name the one file, person or folder they're about.** This covers
  deleting, moving, importing, downloading, sharing, swapping and merging.
- `a7b0ff2db` **A filter type you pin is pinned on every page.** Each page kept its own pins. The
  ones you already pinned are kept.
- `a7b0ff2db` **Cards are one flat color.** A card used to shade from its top-left corner to its
  bottom-right one.
- `several commits` **Other minor UI improvements.**

### 🆕 Additions and New Features

**Swaps**

- `6130e0f43` **Swaps is now a page in the sidebar.** It holds requests, swaps in progress, the
  devices you've swapped with and past swaps.
- `492b0d68d` **Guests can ask for a swap.** They can ask for files, a person, Site, tag, folder,
  Collection, Photo Set or song. You approve or decline, and you can undo a decline.
- `492b0d68d` **Sift remembers which files a guest was already sent.** Approve leaves those out
  unless you tick Send again.
- `7731bf9d2` **A swap's receipt opens to the files, people and tags it counts.**

**Guests**

- `a4dea5525` **Share with several guests through a group.** Create one under Groups of guests in
  `Settings > User Management`. A guest you remove stops seeing what only the group gave them.
- `a4dea5525` **Messages holds what was sent to you.** You can answer a guest's request from there.

**Photo Sets**

- `64011e032` **Create a Photo Set from a folder.** Right-click it on Browse and choose Create a
  Photo Set. It works on several folders and has an Undo.
- `959a8cf3e` **Create a Photo Set from a ZIP file the same way.**

**Theater and the mini player**

- `64011e032` **Open a selection in Theater and it plays across the cells in order.** A wall with
  nothing chosen asks how to start.
- `f75e016cc` **A Loop opened in Theater plays only the part you saved.** Two Loops of one video
  take two cells.
- `959a8cf3e` **A cell's menu has Clip, Screenshot and Quality.**
- `a4dea5525` **Keep on top moves the mini player into a separate window.** In the Sift app, that
  window stays above your other programs.

**Faces**

- `a4dea5525` **Subscribe to a facial fingerprints file at a web address.** Sift checks it once a
  day for a newer one. The people you confirmed stay.
- `0ee7d1455` **Create a person asks when someone already has that name.** You can add the faces to
  that person or create another.
- `1d62d7ea5` **Undo a No to one face.**

**Organize and backups**

- `a4dea5525` **Remove extra copies automatically.** It's off until you turn it on under Exact
  duplicates in Organize, and you can undo it.
- `9adcce2ad` **Keep all on Duplicates has an Undo.**
- `64011e032` **Keep automatic backups by day, week and month.** If you lower a number, Sift first
  shows which backups it would delete.

**Graphics cards**

- `880733801` **AMD graphics cards are tested and supported.** On a real AMD card, Smart Search took
  62.2 ms a file where the CPU took 196.7 ms (68% less), and face recognition 97.5 ms where the CPU
  took 254.0 ms (62% less). The download is 25 MB.

**Finding out why**

- `a4dea5525` **Record something slow and see what held it up.** Press Start on the Logs tab of
  `Settings > Tasks and Activity`, do the slow thing, then press Stop.
- `7c2dd70ca` **A save that held others up says where its time went.** Its line in the log splits
  the time into the statements, the commit and the rest.
- `6ec027086` **A greyed control says why.** Point at it to see what to do first.
- `73667a94e` **The Smart Search icon is always in the search box.** When Smart Search can't be
  used, the icon says why. If you're an admin, click it to open the setting.
- `a5a767066` **Failed sign-ins from outside your network open to the hour they happened.**

**Browse and Insights**

- `e3995fc06` **Browse, Favorites, Hidden, Loops and Recently viewed can each open with a saved
  filter.**
- `64011e032` **Insights has four new cards about how you use Sift.**
- `64011e032` **A new library opens with a first look around.** Your first swap has a two-step tour.

### 🪲 Fixes

**Privacy**

- `4f1030ff3` **History no longer names what was in Hidden while Hidden is locked.** An admin's
  History could name a hidden folder, a deleted file, or a person or Site that had been merged. It
  now leaves out what was in Hidden when it was deleted or merged.
- `15b61c268` **A task's file count no longer gives away hidden files.** While Hidden is locked, the
  line and its report leave them out. For older tasks, no count is shown.
- `8e0147de4` **A recap no longer names a file you hid after the recap was created.** The first and
  last file of a day could still be named while Hidden was locked.
- `de3755ed0` **A name merged away while its person or Site was in Hidden stays hidden.** After a
  merge, the hidden name was kept as another name of the one you kept, and showed while Hidden was
  locked.
- `aab672a36` **Five Insights figures leave out hidden files while Hidden is locked.** They are
  Questions answered, its split by card, Faces named, Faces found and Files fingerprinted.
- `3c3483ca2` **The list of what's shared with a guest no longer names what you keep in Hidden.** It
  shows only the kind until you unlock Hidden.
- `5948e5683` **Sift locks itself even if the first try fails.** If the one request to lock failed,
  Sift used to stay unlocked. It now asks again every 15 seconds.
- `1449ff4a6` **A Site's card no longer counts another User's Loops and Collections.** A guest with
  Hidden unlocked could see the wrong number.
- `78cb01824` **While Hidden is locked, adding a song with a hidden song's name no longer gives back
  the hidden song.**

**History**

- `3b04d18ab` **History names a file that has no title in Collection, Photo Set and song lines.**
  Such a file used to be left out of the sentence. These lines now say the file's name on disk, as
  the rest of History does.

**Security**

- `58f669928` **The tunnel program is built with a patched Go release.** A scan reported 24
  published advisories against the last build, most in Go's own web and encryption libraries;
  it reports none against this one.
- `85c4a04d0` **An admin signed in from outside your network is no longer shown disk paths.** The
  name of the computer running Sift is left out too.
- `64011e032` **A connection that never finishes its request is closed.** Requests from outside your
  network now have a port of their own.
- `e48a0dbf7` **The tunnel program listens on one network address only.** It used to listen on all
  of them, which made Windows Firewall ask about it.

**Guests**

- `bca547ca8` **A guest keeps every file that another share gives them.** After you stopped sharing
  many files, some of those could go missing for that guest.
- `e5ab6f6ec` **A guest's search in Settings offers only settings they can open.**
- `31c7c2d88` **The sharing mark says when every guest it's shared with has sign-in turned off.**
  The share stays as it is, and they see nothing until you turn sign-in on.
- `c7b520420` **A file you take off a tag or a person leaves a guest's open screen in about half a
  second.** Its picture could stay on their screen for up to 10 seconds. The file itself was refused
  throughout.
- `67e94641e` **Moving many files out of a shared Site tells a guest's open screens once.** With
  five of their screens open, the save went from 6.6 seconds to about 1 (85% less).
- `8ddf9aed8` **A page still loading when files are taken from a guest is loaded again.** It could
  draw the tiles of files that had just been taken. The files themselves were refused throughout.
- `48d02fd3b` **The Sharing window shows what's set for a guest whose sign-in is turned off.** It
  also says they see nothing until you turn it on.
- `78cb01824` **A sharing choice you haven't applied yet stays when the page updates.** It used to
  be cleared.

**Swaps**

- `66662fc02` **On a swap's offer, you can tick a file that only looks like one of yours.** The file
  that is exactly yours stays unticked.
- `78cb01824` **A swap that's cut off says whose library the added files are in.** A device that
  only sent files used to say they were added to your library.

**Library and scanning**

- `d3d6d0c0e` **Change location refuses a folder that can't be written in, before anything moves.**
  A new library is refused there too, and inside a library folder.
- `6d6982fd4` **A folder Sift isn't allowed to write in is no longer treated as writable.** Sift now
  says so when you add the folder, and refuses a rename or an edit there with the reason.
- `af08cb047` **Scan no longer says nothing is waiting when it can't reach a folder.** It names each
  folder, with a link to `Settings > Folders`.
- `78cb01824` **A file that couldn't be deleted goes back on the page, and Sift says it couldn't be
  removed.**
- `6f81a94c4` **Move folder says plainly that Sift has no Undo for the move.** The dialog, called
  Change location in 0.2.5, used to say you could undo it by changing the location back, which Sift
  doesn't allow.
- `a8508612c` **A folder you create during a scan is no longer taken for one that's gone.** The scan
  had listed your folders before you created it, so Sift could drop its record of the new one.
- `674cd60cb` **An archive with a picture Sift refuses is no longer unpacked at every scan.**
- `5143e5137` **A ZIP file's Photo Set stays deleted.** It used to come back at the next scan.
- `e7c90d3de` **Videos with non-square pixels keep their shape in thumbnails and previews.**
  Generate creates the pictures of files you already have again, once.
- `1a9e6cf9f` **If Sift can't run ffmpeg, the task says so.** Files used to be marked unreadable for
  it.
- `78cb01824` **An imported picture is tried again after a failed read.** When its drive or share
  didn't answer in time, Sift used to leave the picture without a fingerprint.
- `e591dc4c4` **Import settings for one folder work when the library's are off.**

**Browse, filters and search**

- `3de491276` **A slow save no longer lands on the next thing you open.** Tags, notes or artists
  could be saved to the wrong person, Site or song.
- `b5371c144` **The Folder filter counts every file in a folder and in the folders below it.** Under
  a person, a Site or Viewed it used to count only the files directly in each folder, which 0.2.5
  listed as a known limit.
- `48d02fd3b` **Sharing status in the filter panel offers Shared, Restricted and Not shared.** It
  counts files shared in any way, where it used to count only those shared one by one. On 352,027
  files with 27.6% shared, its first load takes 0.23 to 0.33 seconds, Shared opens in 0.33 and Not
  shared in 0.39.
- `238eb836a` **A Collection filtered down to no files no longer reloads without stopping.**
- `238eb836a` **A search takes up to 32 filters, and says so at the limit.**
- `e3f3505fc` **Taking back an excluded tag keeps "all of these".** The filter used to turn into
  "any of these", which found far more files.
- `176b6c185` **A file Sift can't reach is marked on every wall.** Collections used to say
  Importing.
- `48d02fd3b` **Rating always offers Not rated, and an empty column says why it's empty.**
- `9596ea67a` **Rating lists 5 stars first, and an empty filter column shows no empty box.**
- `78cb01824` **On a phone, Filter and sort opens on the screen.** It used to open below the bottom
  edge.
- `78cb01824` **You can sort a search by Newest first.** Choosing it used to change nothing.
- `78cb01824` **The Added filter takes a day before 1970 on Windows.** It used to fail.

**Faces and Smart Search**

- `e3872d665` **Deleting a group of faces deletes every face in the group.** Only the first 12 were
  deleted before, and the rest stayed.
- `c0613a037` **A face you answered No to isn't asked about again.** It used to come back when you
  reloaded the page.
- `0854ec5f4` **A switch to new Smart Search models that you cancel stays canceled.** Describe again
  starts it again.
- `1aaeaf65d` **The small groups in Organize no longer hold up the rest of Sift.** You can keep
  working while the pictures load.

**Player and Theater**

- `959a8cf3e` **A change of Quality plays the video instead of leaving a blank picture.**
- `66244332a` **Theater starts a video on a busy network share in less than half the time.** With 16
  other readers on the share, press to playing went from 2.4 seconds to 1.1 (55% less).
- `ea2f26e71` **Theater skips a file that was moved.** If it can't reach any, it says the files may
  have been moved or their drive may not be connected.
- `66244332a` **A picture inside an archive opens without waiting behind an import.** Of 120 opens
  during an import, 8 took over a second before and none after. The usual wait fell from 276 ms to
  100 ms (64% less).
- `0579dfcf4` **A menu opened from the player's bar stays open.** The bar used to hide after a
  second and close the menu with it.
- `1a9e6cf9f` **Player and Theater shortcuts wait while a dialog is open.** Pressing a letter such
  as R in a dialog, outside a text box, used to change Repeat on the player behind it.

**Tasks, Insights and backups**

- `82ad5424a` **Optimize finishes while another screen is reading.** It retries folding the
  database's log for about three seconds, where one read in the way used to leave it unfolded.
- `82ad5424a` **The Tasks page loads while a scan with no set timing waits.** It used to fail
  outside quiet hours.
- `d0710abc0` **Deleting a page of extra copies deletes every copy on the page.** It stopped after
  24 without saying so.
- `a4dea5525` **Cleanup asks you to count again before it deletes from a count more than an hour
  old.** The question used to quote a count that could be days old, so the number deleted could
  differ.
- `63730d6ad` **Eco mode for other programs no longer steps back for work Windows does for Sift.**
  With only Sift working, what it counted as other programs fell from 19.8% of the processor to 2.4%
  (88% less). A heavy program started beside it was still caught within 5 seconds.
- `5cb8254cf` **Generate's Time left shows a time within seconds.** On a run of 300 videos it said
  Calculating until the end, and it now shows a range after 5 seconds. 0.2.5 listed this as a known
  limit.
- `b921bac8d` **Generate's Time left holds the real finish inside its range.** On a run of 900
  videos with 8 minutes left it read 98 to 166 seconds, and it now reads 359 to 607.
- `7409ab35b` **Compress names a copy by its real size when it can't reach the size you chose, and
  History says so.** The file's name used to state the size you asked for, even when the copy was
  larger.
- `78cb01824` **Compress waits about 10 minutes for its sample.** It used to give up after about a
  minute, and a busy computer can take longer than that.
- `8c49468b5` **Activity's counts agree with each other.** Canceling one task no longer marks
  another as canceled.
- `727deebc4` **A drive that can't be measured isn't measured again at every start.** Each try
  paused your tasks.
- `e3995fc06` **Insights counts the time you spend in Sift.** It used to count how long the window
  was open. Earlier days are counted again once.
- `51f68a0fb` **Duplicate in Backup always shows its sizes.**
- `4e65b6a3b` **A pass over extra copies that is stopped partway goes on where it stopped.** It
  failed when a removed copy was under a name starting with `~`.
- `812d2be0a` **A file with an impossible date in its name no longer stops the automatic
  backup.**
- `fb2032de6` **A folder Windows refuses is said to be not writable when Sift runs as an
  administrator.** It used to read as writable.
- `d624903e4` **A failed task says why in one whole sentence.** It used to show a fragment, or a
  tool's own text.
- `78cb01824` **A window left open tells you when Sift runs a later benchmark.** It used to stop
  listening after the first one. The benchmark's notes now say up to 10 minutes, where one said 5.

### 🗑️ Removals

**Organize**

- `64011e032` **Sift no longer looks for shoots to turn into Photo Sets.** Create a Photo Set from a
  folder instead.

### Known limits

Still slower than a second:

- Recaps and the filter panel in the first 7 seconds after you hide a large folder: 1.0 to 1.3 s.
- A search of one or two letters alone: about 1.2 to 1.5 s.
- The first Smart Search in the 5 seconds after a start: about 5.5 s. From 14 seconds after a start
  it takes under a second.
- Deleting a person or a Site that's on many files holds up other saves until it ends: about 24 s
  for a person on 20,000 files, and about 5 s for a Site on 3,000.
- A move made while Sift is still finishing an earlier large move out of a shared Site or folder:
  about 28 s.
- With nearly every file shared with a guest (349,882 of 352,027), opening Shared in the filter
  panel takes about 1.1 s, and the first load of Sharing status about 0.9 s.
- When a large move leaves a guest some of the files through another share, their open screens show
  none of those files for about 10 seconds.

Also:

- In turbo mode with every task running, History, Search, Folder files and Browse can take 1 to 2
  seconds to open on a 16-thread computer. Eco mode, which Sift uses while you're working, keeps
  every screen inside a second at about 58% of turbo's pace.
- Generate's Time left shows nothing once it reads under a minute.
- For most of a minute after a very large share, the Sharing status counts can differ from the files
  they open.
- Intel graphics cards aren't supported. Without an NVIDIA or AMD card, Sift runs its models on the
  CPU.
- While Hidden is locked, History can also leave out an older entry that was never in Hidden, when
  Sift has no record of whether it was.
- If you delete a folder inside one that's in Hidden and later show the upper folder again, History
  lines that name the deleted folder stay out until Hidden is unlocked.

## 0.2.5 - 2026-12-19

### ✨ Changes & Performance Improvements

**Speed**

- `several commits` **The typical measured wait is 94% shorter than in 0.2.4.** That's the median of
  59 before-and-after measurements, and 15 of them are over 99% shorter. Each is a wait that was
  worked on, so it isn't an average for the whole app.
- `9a6a3b365` **Walls, sorts and filters open almost immediately.** The filter panel for a whole
  library went from 852 ms to 1.5 ms, and a page of Random from 150 ms to 1.8 ms.
- `3fb5059a6` **Photos open faster for Faces and Smart Search.** On a local drive, Smart Search
  reads 324 photos a second, up from 172. Faces reads 92, up from 62.
- `8a43c4e9c` **Files on a network share open faster.** The wait fell from about 320 ms to 110 ms.
- `9a6a3b365` **Settings screens open without waiting for totals.** A number that isn't ready yet
  says so.
- `9a6a3b365` **Organize fills in card by card.** Faces to confirm went from 784 ms to 48 ms.
- `9a6a3b365` **The app takes typing as soon as its window opens.** It used to ignore the keyboard
  for 5 to 6 seconds.
- `9a6a3b365` **Sift starts and stops sooner.** The first start after an update went from 21 to 15
  seconds, and stopping during tasks from 31 to under 3.
- `9a6a3b365` **Pictures load as they come into view.** A folder's cover went from 970 ms to 6 ms.

**Search**

- `3bca89553` **Smart Search finds the right picture more often.** It comes first 91.4% of the time,
  up from 83.6%. Your library keeps searching the old way until the new descriptions are ready.
- `9a6a3b365` **Word searches are much faster.** A search sorted by relevance went from 6.7 seconds
  to 0.2.
- `9a6a3b365` **Searching by what things look like is faster.** The same 200 results now take 78 ms,
  down from 1,931 ms.
- `9a6a3b365` **Similar to this is faster.** The slowest case went from 2.6 seconds to 0.1.

**Hiding, sharing and History**

- `9a6a3b365` **Hiding and sharing respond as soon as you press.** Showing a Site of 38,809 files
  again went from at least 25 seconds to 2 ms. Counts may read low for a few seconds.
- `9a6a3b365` **History opens much faster.** A Photo Set's History went from 7.5 seconds to 0.02.
- `1174ac340` **History shows one line for a change to many files.** Show each lists the files, 100
  at a time.

**Scanning and tasks**

- `1174ac340` **Scan skips what hasn't changed.** Scanning 20,000 known files again went from 15.8
  seconds to 1.4. ZIP files that haven't changed stay closed.
- `1174ac340` **Tasks go straight to the files that need work.** On 313,000 files with 7 left to do,
  finding them went from 6.3 seconds to 0.07.
- `1174ac340` **Run starts immediately.** It no longer counts your whole library first.
- `9a6a3b365` **Duplicates compares only what changed.** A check of the whole library went from 472
  seconds to 8.
- `9a6a3b365` **Fingerprinting is about three times faster.** It handles about 50 files a second, up
  from 15 to 19.
- `3fb5059a6` **Work on a fast drive no longer waits for a slow one.** Each drive gets its own share
  of the work.
- `40a13d27d` **Playing a video takes priority over importing.** This applies when both use the same
  network share.
- `40a13d27d` **Files moved inside a network library show up within a minute.** It could take almost
  9 minutes.
- `9a6a3b365` **Time left is far more accurate.** Scan's estimate held the real finish in 91% of
  minutes, up from 37%. When Sift can't tell yet, it says Calculating.
- `ec3966659` **A waiting task says what it's waiting for.** It also says so when a folder doesn't
  answer.

**Saving, deleting and backups**

- `9a6a3b365` **Backups no longer hold up saves.** The longest wait went from 72.5 seconds to 0.02,
  and the backup shows its percentage.
- `1174ac340` **Large changes no longer hold up everything else.** Adding 5,000 files to a
  Collection blocked other saves for 9.9 seconds, and now for 0.3.
- `3bca89553` **Deleting many files is quicker and shows its progress.** Files stay on screen until
  they're gone, and any that stayed say why.
- `9a6a3b365` **Merging People or Sites no longer stalls search.** Updating search went from 34
  seconds to 0.04.
- `920a557d8` **Maintenance no longer freezes Sift while it looks for leftovers.** On 300,000
  pictures the check went from 12.5 seconds to 1.4.

**Swaps**

- `3fb5059a6` **A swap finishes only when every file has been accepted.** Ending one early keeps
  every file you already received whole.
- `5856932f8` **Every step of a swap shows one list.** You choose what to take by group or by file.
- `3bca89553` **Swaps check for free space and name each file's song.**

**Faces, files and Theater**

- `40a13d27d` **A face shows one mark.** It's a question when it needs your answer, or a ring when
  Sift named it.
- `40a13d27d` **When a file is in several places, Sift asks which copy to change.** This covers
  Modify, compress, rename and move.
- `2bc16c2ae` **Files in an archive show their full path.** You see which archive they're in.
- `9a6a3b365` **Theater plays up to four videos.** A saved wall keeps its first four, as a Grid.
- `40a13d27d` **The top bar stays on one row.** Filter, Sort by and tile size are always there.

**Settings and tasks**

- `b3d4f3ad5` **Settings panes are shorter.** Long lists, the Task Queue and rarely used forms start
  folded, and Performance shows each drive as one row. Tasks and Activity went from 4,457 to 1,956
  pixels tall.
- `b3d4f3ad5` **Settings moved to where you'd look.** Who can reach Sift is one group on Privacy and
  Security, guest rules are on User Management, libraries are on General, and a folder's import
  settings are on Folders. Old links land on the new place.
- `b3d4f3ad5` **Each recognition switch has one home.** Faces, Smart Search and Watermarks turn on
  or off on their own pane.
- `b3d4f3ad5` **Buttons start with what they do.** Create folder, Show similar and Choose layout
  replace labels that only named a thing.
- `b3d4f3ad5` **Time left is a range.** It reads "About 2 hours to 4 days", and adds "slower in eco
  mode" while Sift holds back.
- `b3d4f3ad5` **Tasks count each file once.** Identify used to count a file once for every kind of
  recognition.
- `b3d4f3ad5` **Every act on a selection puts it away when it works.** If one is refused, your
  selection stays so you can try again.

### 🆕 Additions and New Features

**Library and folders**

- `3fb5059a6` **Move your library to another drive or NAS without importing it again.** Copy the
  files with any tool, then use Change location in `Settings > Library`. Sift checks the new place
  first, and you can undo it.
- `3fb5059a6` **Pick several folders and act on them together.** In `Settings > Folders`, you can
  scan, enrich, hide or share them, subfolders included.
- `c6685fbde` **Clear entries for files that are gone from disk.** It's under Cleanup in `Settings >
  Maintenance`. Sift looks for each file again before it removes the entry.
- `1174ac340` **Remove from Sift keeps a file out of later scans.** It stays out even if it's moved
  or renamed. Bring it back from `Organize > Skipped`.

**Browse and files**

- `3fb5059a6` **See how much space your selected files take.** The total is beside the number
  selected.
- `3fb5059a6` **Open in Explorer shows a file in its folder.** It's in the file's menu in the Sift
  app.
- `3bca89553` **Play runs the files you picked, one after another.**
- `3bca89553` **Add to filter narrows Browse to what you picked.** It works with people, Sites, tags
  and Collections, and matches any or all of them.
- `3bca89553` **Rename a tag from its own page.**
- `3bca89553` **Undo a change to a Photo Set from its History.**

**Swaps**

- `3fb5059a6` **`Settings > Swaps` lists your past swaps.** Each has its receipt and an Undo, which
  keeps any file you've changed since.
- `3fb5059a6` **Swap again starts a swap with someone you've swapped with before.** Only their
  device can join.
- `3bca89553` **A swap can go one way, to the side that starts it.** They receive files without
  offering any.
- `3fb5059a6` **Take a file that only looks like one you have.** It starts unticked, and you choose.
- `3bca89553` **Both devices prove who they are before a swap.** Nothing is shown until you both
  confirm the code matches. Both sides need this version.

**Performance**

- `3fb5059a6` **The benchmark takes 10 minutes at most.** It tests each drive and your graphics
  card, with a countdown and Cancel. On a new library it runs before the first import.
- `3bca89553` **Download every model in one press.** Sift offers it after the first sign-in on a new
  install.
- `3fb5059a6` **Turn off Windows' signing requirement, which can speed up a slower NAS.** It's in
  `Settings > Performance` in the Sift app. You give your password first, and Sift reminds you to
  turn it back on.

**Graphics cards**

- `3bca89553` **AMD graphics cards are now supported.** Sift runs its models on an AMD card, as it
  does on an NVIDIA one.
- `3bca89553` **Sift picks the graphics card by itself.** You can still choose the CPU. Intel cards
  use the same method as AMD but haven't been tested.

**Security and sign-in**

- `920a557d8` **Sift can be put on a web address safely.** It refuses anyone outside your network
  until you set a Public address in `Settings > Privacy and Security`. If you already use a proxy or
  tunnel, set this first.
- `920a557d8` **Admins need a code to sign in from outside.** Set it up with an authenticator app in
  `Settings > Profile`. Guests can use codes too.
- `920a557d8` **Away from home, Sift asks for your password before sensitive changes.** Examples are
  adding a User, sharing, and renaming or deleting files.
- `920a557d8` **See where you're signed in, and sign out any device.** Failed sign-ins are counted
  too.
- `35de643cf` **Sign everyone else out in one press.** It also cancels unused invite links.
  Restoring a backup does the same.
- `920a557d8` **Invite a guest with a link.** It works once, for a week, and they choose their own
  password.

**Guests**

- `2660ea8de` **Guests can make collections of their own.** Only that guest sees one, filled from the
  files they can see. Admins find them under `Filter > Whose > Guests' collections`.

**Moving files**

- `b3d4f3ad5` **Finished files move to their long-term folder by themselves.** Give a folder a rule
  in `Settings > Folders`, and Sift moves each finished file to the folder you name, on any drive.
- `b3d4f3ad5` **You can move files to another drive.** Sift copies the file, checks the copy, and
  only then removes the original. An interrupted move finishes or undoes itself at the next start.
- `b3d4f3ad5` **Small files move several at a time when that is faster.** On a slow test share, 200
  small files moved in 72% less time.
- `b3d4f3ad5` **An archive moves with its pictures.** Each picture keeps its People, tags and Loops.
- `b3d4f3ad5` **Downloads wait for room.** When their drive is nearly full, Sift moves finished
  files off it first.
- `b3d4f3ad5` **Change location works for any folder.** Its sharing, settings and rules come along.

**Users**

- `b3d4f3ad5` **See everything a guest can see.** User Management lists what's shared with a guest
  by kind, with file counts, and what's restricted for them.
- `b3d4f3ad5` **Guests can add a Collection from Collections.**

### 🪲 Fixes

**Library and scanning**

- `20135b30f` **A folder that is still being scanned says so.** Its folders show in Settings as
  they're found, instead of "No folders inside this one."
- `2bc16c2ae` **Folders that looked empty show their files again.** A scan that couldn't read a
  folder on a network share could lose track of its files.
- `2bc16c2ae` **A scan no longer drops folders it couldn't read.**
- `2bc16c2ae` **A folder's count matches what you see in it.** Each file counts once, however many
  copies there are.
- `3bca89553` **Scan no longer gets stuck on files that have no copy left.**
- `1174ac340` **Videos with an unusual color tag can be read.** They used to fail after three tries.
- `3fb5059a6` **Thumbnails work wherever Sift's data folder is.**

**People and faces**

- `20135b30f` **People and tags under Show each in App History ask for a picture only when they have
  one.** Each one without a cover used to add an error to the console. A person deleted since is
  struck through, as a deleted file is.
- `2660ea8de` **A folder named for one person is no longer filed under somebody else because their
  faces were matched in it.** The folder's own name decides, or Sift asks.
- `a8b07b281` **Names given that way earlier can be taken back with one console step.** Close Sift,
  run `python -m sift.wiring.folder_names` to see what it would remove, then run it again with
  `--apply`, which refuses a library that Sift has open. A name stays where that person's face is on
  the file or in its archive, and each folder gets one History line with an Undo.
- `2660ea8de` **The working mark after a Yes to faces goes when re-matching is paused.** It used to
  spin until the paused task was resumed.
- `2660ea8de` **A name on a file shows where it came from.** A name that a folder, a file name or a
  stash-box put there carries that origin's mark on its chip and on its card.
- `2660ea8de` **A person whose cover file is gone gets a new cover.** Sift picks their next picture
  that is still there, or shows the letter.

**Browse, filters and search**

- `3fb5059a6` **Filter lists no longer flicker when you pick several values.**
- `2bc16c2ae` **Filters search every value.** They used to stop at the first 200.
- `2bc16c2ae` **The Folder filter finds any folder, however deep.**
- `9a6a3b365` **Random is shuffled properly.** Neighboring files no longer stay together.
- `9a6a3b365` **A Username's filter panel counts only that Username's files.** Its fifth page opens
  again too.
- `5856932f8` **A change you make stays on screen.** A slow refresh could briefly bring the old one
  back.

**Moving, deleting and Undo**

- `9a6a3b365` **Undo puts a moved file back in its folder.** If it can't, it says why before it
  moves anything.
- `3bca89553` **A file that moved is never deleted at its new place.** Sift tells you it moved
  instead.
- `9a6a3b365` **A rename interrupted by a restart carries on.** Undo still brings back every name.

**Tasks and the Sift app**

- `20135b30f` **Settings menus explain each choice under its name.** How Hidden hides files, Video
  quality, the Faces choices, the stash-box rules and others say what each choice does, and the
  settings pages of the docs say the same.
- `20135b30f` **Enter saves in every one-line box that has a button to press.** It never answers a
  question about deleting something.
- `20135b30f` **The Status column on Tasks and Activity stays inside its column**, on a wide window,
  a narrow one and a phone.
- `20135b30f` **A task you paused part by part says Paused.** It used to say it was waiting for Scan,
  Generate and Fingerprint.
- `20135b30f` **Time left no longer counts paused tasks.** A paused task made other tasks' time left
  look days longer.
- `20135b30f` **Generate on Tasks counts files, not pictures.** A video waiting for its preview and
  its strip used to count as two files.
- `40a13d27d` **Pause all tasks survives a restart.** It lasts until you press Resume.
- `2bc16c2ae` **Identify picks up files that arrive while it runs.**
- `920a557d8` **The app waits for a long first start.** It used to say "Sift has stopped" while it
  was still checking a large library.
- `9a6a3b365` **Organize shows the real number waiting.** Two of its cards stopped at 5,000.
- `2660ea8de` **Run now on a paused task says it's paused.** The run is queued and starts when you
  press Resume in Activity. It used to say "Started" and then not start.
- `2660ea8de` **A task with nothing left to do says Up to date.** Files it left out are counted in a
  quieter chip beside it, which still opens them with the reason. The time left counts files that
  start only when you press Run now.

**Theater, swaps and cookies**

- `9d43b3a8b` **Theater converts files it can't play.** They carry on from where they were.
- `35de643cf` **Starting a swap waits for the tunnel to be ready.** It could say the provider gave
  no port.
- `9a6a3b365` **Checking cookies no longer guesses.** If it can't tell, it says so and changes
  nothing.

**Security and guests**

- `20135b30f` **A guest's first page opens.** It could fail while their counts were being refreshed.
- `20135b30f` **A guest's screens no longer ask for what only an admin may see.**
- `20135b30f` **A guest who reaches a Collection limit is told which one**, when making a Collection
  or adding files to one.
- `a2b1c36cb` **Guests no longer see private details.** Folder locations, admin notes, and names
  from files you didn't share stay hidden.
- `35de643cf` **Guests who can't save files can't drag them out either.**
- `35de643cf` **Hidden locks on time even if the browser was closed.** Simple PINs such as 123456
  are refused.
- `35de643cf` **Very large requests can't fill Sift's memory.** Changes sent from another website
  are refused.
- `920a557d8` **The tools that read your files can do less.** They can write only the file they're
  creating and can't start other programs.
- `920a557d8` **A window showing another computer's Sift can do less on yours.** It can't read your
  clipboard or start a drag unless you click.
- `35de643cf` **A saved login never follows a download to another Site.**
- `35de643cf` **Proxies such as Cloudflare are told not to store anything Sift sends.**
- `9a6a3b365` **The database engine is updated to SQLite 3.54.1.** It fixes a fault in how SQLite
  resets its log.

**Found while finishing 0.2.5**

- `b3d4f3ad5` **Change location moves only the folder you chose.** From a library folder's menu, it
  also took every other library folder in the same parent folder.
- `b3d4f3ad5` **A busy CPU no longer stops a drive from being measured.** A measurement that can't
  run gives up after 20 seconds instead of 120.
- `b3d4f3ad5` **A task with files waiting for you no longer says Up to date.**

### 🗑️ Removals

**Theater**

- `9a6a3b365` **The preview strip and the Stage View layouts are gone.**

**Tasks**

- `ec3966659` **The countdown beside Calculating is gone.** A task shows a range of time left
  instead.

**Search**

- `2bc16c2ae` **Suggestions no longer appear for one or two letters.** They start at the third, and
  Enter still searches for fewer.

**Guests**

- `a2b1c36cb` **Guests can't change their own sign-in unless you allow it.** The choice is in
  `Settings > Privacy and Security`.

**Sign-in**

- `3bca89553` **Signing in again on the same browser replaces the old sign-in.** You no longer
  collect duplicates of the same device.

### Known limits

Still slower than a second:

- Hiding a whole library folder of a quarter of a million files: about 1.5 s.
- A search of one or two letters alone: about 1.2 s.
- The filter panel's fifth page: about 1.5 s.
- Insights' recaps while Hidden is locked, which settle about 2 s after a hide.
- The first search by what things look like, in the seconds after a start.
- Generate's Time left says Calculating while previews or sprites have no pace of their own.
- Merging two people with 10,000 files each holds saves for about 1.5 s.
- The Folder filter's counts under another filter are the files directly in each folder.

## 0.2.4 - 2026-10-10

### What changed for you

- **Library tasks: correct, fast and fault tolerant.** A folder scan writes its plan and
  resumes from where it was: a restart no longer costs it an attempt, and every file it had taken
  in keeps its probe and its place in Search (one kill mid-scan: 101 s to the next new file before,
  31 after; 100 files left out before, 0 after). A cancel leaves nothing owed, whether the scan was
  running or waiting. A library folder that stops answering holds the scan and carries on when it
  answers again, instead of failing it. A full disk is a wait, not a failure.
- **Imports read each file once.** On a network share a file is copied into Sift's cache once and
  every task reads that copy; a picture is probed by one ffprobe and decoded once for its tile, its
  fingerprints and the three Identify passes (a photograph's import reads about 2 times its size
  where it read 6, and launches 2 tools where it launched 6); an archive's pictures are kept for
  their passes. A scan you press, a folder you move or a file you name reads ahead of a
  whole-library scan.
- **The queue claims by kind.** The work queue seeks each kind's next file instead of walking its
  rows (the claim 119 ms to 0.03 ms at 284,000 queued), no task waits for a whole scan to finish,
  idle workers wake for work they can take, a settle such as face grouping runs during the run that
  asked for it, and the duplicates pass compares nothing when no fingerprint changed (105 s to 0).
- **The screens go first.** A task's statements yield to a request you are waiting on, and the
  Tasks page's long reads are kept and refreshed behind the answer.
- **Time left says "Measuring." until it can say a figure**, priced from a pace measured across
  runs, never from another device's profile; a run is its batch; a family's workers are the ones it
  can use.
- **Failures are classified before a retry.** Broken bytes are refused once with the decoder's own
  words; a disk or share error, a busy database and a tool that ran too long wait before trying
  again; a missing copy is a hold when its share is away and a refusal when its folder answers.
- **Browse no longer flashes while an import runs**, and a file that was moved says so in the
  player ("Sift can't reach this file where it last saw it", with the scan that finds it named)
  instead of blaming its codec.
- **One chooser for Add a folder and Migrate from Stash**, with Browse this device in the window
  and in a browser; Migrate from Stash chooses the database file itself.
- **The benchmark prices Faces and Smart Search from their own runs**, reads small files and times
  the listing, and the Performance pane shows Sift's achieved rate against what a drive or share
  can give.
- **The log keeps what a diagnosis needs**: one summary line per task at Normal, the per-file
  lines at Detailed, and a job's bytes counted truly.
- **Insights counts what happened.** A Theater wall counts one hour per hour its cells played,
  never its idle span; time falls on the day it was spent; a sitting stops counting after 15 minutes
  of a picture or three plays of a video; files, People and Sites viewed leave a wall's cells out;
  a finished day waits for its evening and is counted again when a later write reaches it;
  deletions count. Insights adds every day up again once after this update.
- **Every figure says what it counts**, one hover away; the Stats press at the end of Insights'
  tools row shows every figure of a period as tables with a Copy.
- **Charts read on the bar**: each bar, day and hour carries its figures in a tooltip, from the
  pointer and the keyboard; the "in figures" table under a chart is gone.
- **Alongside**: on Week, Month, Year and All, what moved together in your own record, said with
  its sample and never as a cause.
- **A recap of each day**, beside the week's, the month's and the year's; `Settings > Insights`
  turns each kind on or off. A recap re-counted after a correction says so in History.
- **A recap's cards are one size** as you turn through them, a Site's mark whole on its card, and
  the saved picture is the card as you see it.
- **Your year, as a deck of 18 cards**: the five files you viewed most as a mosaic, the first and
  last file, the first month against the last, how one visit went, People month by month, the
  year's days, and a closing card of six figures. Tick cards and save them as pictures, one file
  each; save a year's or a month's deck as a video, with the cards' own motion; keep the year's
  lists as Collections with one press, never created on their own.
- **Insights is a board of tiles that fills the window**: the period's headline, the time viewed
  with its bars, the top People as faces, the top file, the Sites as marks, the days and the counts
  on the first screen, then the rest by family, each in its colour; every tile opens its own table
  on Stats, which has an index, a panel per table with a small chart, and a way back. "See today's
  recap" (this week's, this month's, this year's) beside Stats, on the tabs' line.
- **The popout player's Repeat and Shuffle are in its drawer**, beside Randomize, as on Theater's
  bar; the row keeps Previous, Play and Next.
- **Faces: a strength bar that is one rate.** How well Sift recognizes somebody is the share of
  their faces it named without asking, drawn full width, with the line under it saying what it
  rests on: imported fingerprints, faces you confirmed, faces Sift recognized. Sift's own picks
  never outnumber the pictures you confirmed; the ones over that are retired with a History line.
- **A facial fingerprints folder keeps more of its photos**: a face too small on the first read is
  measured again at the file's own size, against your library's quality setting, and a face
  turned away is kept for its person and never matched.
- **Faces to confirm: every card one height**, its strip two rows of six with a true "+N"; cards
  of different kinds pack without dead space; a card of several groups shows three and "and N
  more". "Faces to name" is now **Unnamed faces**; a person's card says "awaiting your input".
- **Yes to all on hundreds of faces answers immediately** and agrees in the background, in
  batches, with "Agreeing with N faces" on the card while it runs; after a Yes, a small working
  mark says Sift is matching the rest of the library against that person's face.
- **Add as person opens with its filter box first** and a list of eight rows; "All N on this
  page" and "All N in this group" now pick those faces and open the picker.
- **Back leaves a tabbed screen in one press**, whatever tabs were pressed on it; a link to a tab
  still opens on that tab.
- **A press anywhere on a card opens it**, and every card that opens something lights on hover.
- **The top bar keeps Filter and Sort by longer** as the window narrows: the trail folds first,
  then the tile size leaves, then Add's paste half, and the menus last.
- **Browse says "N moved"**, never "N new", for files already on the wall that moved up because
  you viewed or hearted them, and the wall does not reorder under an open player; the corner
  player's Play through runs on past a picture; a filter chip pressed in Theater lands
  immediately.
- **Sift keeps answering through a busy moment.** A connection that reset while the server was
  busy used to close the door for good: the app went on working its tasks while every page
  and every browser was refused until a restart. The door is opened again on the spot. The
  busy moment itself is gone too: a long task's record of where its time went grew without
  bound and was sorted on every step (20,000 steps 68.6 s before, 0.03 s after).
- **Time left is each task's own.** Every long task's time is its own work at its own measured
  pace, read over enough of its run to hold steady; a task that runs after the scan is no
  sooner than the scan and takes its share of the workers when the scan ends, instead of all
  four sharing one figure. While folders are still being counted, Activity says at least what
  the counted files take. On one library's eleven-hour day, replayed, the windows held the
  later progress in 96 to 100% of samples for four of the five tasks (2 to 75% before).
- **A person's strength bar rates the recognizer.** It is now the share of the faces Sift named
  as them that were right by your answers; a face still awaiting your answer no longer counts
  against them (a person with 3,191 faces named and 572 awaiting read 85% before, now 100%).
- **Tasks wait for the screens only while a screen's own statement runs.** Before, every
  statement of every task waited up to a tenth of a second whenever any page was being
  answered; with the Tasks screen open a page was being answered 91% of the time, so a file
  probe with 39 statements lost about 3 s of its 3.3 s and the tasks ran one at a time. The
  wait is now on each task's record.
- **A cache folder is listed at most once a minute, in one pass.** At one library's ceiling
  every new picture listed 10,000 kept copies again, 7.8 s a time, five times a minute; the
  listing is one pass (10,000 copies 882 to 314 ms) and a minute apart.
- **The filter columns are counted again at a walking pace during an import.** Every bell of
  an import asked every column's count over the whole library again (969 asks in ten
  minutes on one library, 626 ms each); the bells within ten seconds of an answer ask once,
  at the end of the ten.
- **Library tasks say what is true**: "48 waiting, runs as files are imported", "1 left out",
  which opens the files with why each was left out, or "Up to date"; the time left is blank under
  a minute of work; a running Identify or Smart Search pass shows its window instead of "Not
  enough to say yet". "Other tasks" sits under Import tasks.
- **A failed download waits before it tries again**: 30 seconds, then 60, 120, up to ten minutes.
- **A cover picked by default comes from a picture only**, never a GIF or a video; with no picture
  the letter shows. A cover you chose is untouched.
- **A desktop app older than the library it connects to offers its own download**, with the title
  bar's update mark and the banner; `Settings > Logs > Download log` finds the app's own logs.
- **The Logs tab's Warnings are warnings**: slow-statement timing lines are filed as Info; the
  storage figure in Settings answers immediately from the last measurement.
- **Reads stay quick under a Generate**: a History, Search or Organize read beside a busy pass no
  longer waits a timer tick per row.
- **Sharing a large folder or library no longer holds up everything else** while it is applied:
  their files appear over the next few seconds, and taking a share away still applies
  immediately.
- **Fixed: a write that held the library database for more than five seconds** kept warning in
  the log every five seconds after it had finished, and those warnings slowed Sift more the
  longer it ran.
- **A folded History line costs its presses' totals, not their acts.**
- **The release script asks again after a wrong signing password** and signs an already built
  release with `--no-build`.
- **A file is imported, never "arrived"**: every screen, folder setting, help line and the docs say
  imported.
- **Recap cards open with a short headline and a line in a warmer voice** over their figure,
  compared only with your own usual; the plain sentence stays underneath.

## 0.2.3 - 2026-10-08

### What changed for you

- **The Task Queue lists what you pressed, not Sift's own housekeeping.** Counting a folder,
  keeping file details and the other work Sift starts on its own show only as their family's
  progress, unless a step of theirs failed; a press over many files is one row with its steps;
  the list pages twenty at a time; a Done row's time sits under Done.
- **A failed row says why.** It is named for its job, its words wrap, and one line under it names
  the step, the file it was on, the tries and the reason.
- **Activity's Run now is the task's own press**, and a pass or a sub-task can be paused, resumed
  and canceled on its row; the whole queue pauses from Options. A sub-task you have switched off
  no longer counts in its family's status.
- **Importing is folded into Tasks and Activity.** Scan, Generate and Identify are rows under
  Import tasks with their Edit before Run now and what each still has to do on its foot line;
  Folder-specific import settings sit under Identify; Activity and the Task Queue follow Other
  tasks on the same tab. An old Importing address opens the right place.
- **A folder's answer no longer reaches a file whose copy there is gone** while its real copy sits
  elsewhere.
- **A restarted facial fingerprints import passes over the people it already read.**
- **Hidden no longer keeps a person out of a facial fingerprints file or a swap**: Kept local
  keeps a person out of enrichment and the fingerprints file, Do not swap out of a swap.
- **Theater's bar leads with Previous, Play and Next, then All 1 2 3**; Repeat and Shuffle are in
  the drawer beside Randomize. Layouts are named Grid 1x1 to Grid 2x2 and Stage View 1x1 to 2x2,
  with pictures twice their size, and a saved filter chosen with All cells selected lands on every
  cell immediately.
- **The Audio player plays past a picture** instead of turning into the mini player.
- **Opening a chooser no longer shakes the screen** for a frame.
- **Downloading the models works on a Windows that lacks GitHub's root certificate.** Sift
  checks a secure connection against its own bundled roots as well as the computer's, reads the
  computer's roots afresh for every download instead of once at its start, and a failed download
  names the host that failed and what the certificate check said, with the connection's own words
  under it; a refused certificate fails once instead of three times in a second. Every start logs
  which version of Sift it is, and the Download log carries the desktop app's logs too.
- **App History's first page in half the time** (51.5 to 26.0 ms on a copy of a 94,000-file
  library), each act carrying its press; a folder's files for an admin cost 95% fewer database
  steps; sharing a large folder costs a third fewer steps and holds the writer a quarter less.
- **A face in a file whose folder you answered as someone else is asked about, never named on its
  own**, and a person's page says what their picture count means.
- Other minor UI improvements.

## 0.2.2 - 2026-10-07

### What changed for you

- **Browse, the Filter panel and every wall answer from stored counts.** A page of Browse and its
  total cost 99.8% fewer database steps than before on a library of 102,579 files (83 ms to
  1.8 ms); the Filter panel's five columns 99.8% fewer (567 ms to 2 ms), and its numbers are
  drawn the moment it opens, never "Counting..." first; a person's or a Site's tab numbers come
  from one statement (74 to 86% fewer steps); a cover picture's check is 56 to 93% cheaper.
- **The Tasks screen and Activity read stored tallies.** The jobs summary costs 99.8% fewer steps,
  and the passes' "still to do" numbers are no longer recounted from every file every half minute
  while a screen is open.
- **Similar files compares whole files**, ranked in a files index: 86% less time for an admin and
  94% less for a guest, and the strip shows the files that look like this one as a whole.
- **Every screen stays current without a reload.** Favorites, a file's page, Insights, the
  Settings panes, the hover card and the players follow changes made elsewhere within a second, in
  place; a settings change no longer blanks its pane; a new row at the top of Tags or Collections
  slides in while the top is on screen and waits behind a quiet "N new" when you're reading
  further down; guests are told of renames and new tags and collections they can see.
- **Sift's window is on screen as soon as it starts**, drawing the sign-in frame in your theme
  while the library opens, and the real screen takes its place without anything moving; the
  installer ships compiled code (40% less load time); background work starts after the first
  screen has drawn.
- **Turbo mode** is the name of the press out of eco mode, on every screen and in the API, and the
  press takes effect on the workers immediately instead of at their next three-second tick.
- **Renaming a person, a tag or a collection answers immediately**; the search index catches up as a
  job, so a person with thousands of files no longer holds the app for a minute.
- **Presses answer on the press.** Remove from Sift, Modify, Cancel and a tag added show their
  effect immediately and come back only if the server refuses.
- **Download log is three times as fast and says why when it fails.** The archive of a 38 MB
  log took 11 seconds and takes about 3.5 now. When the file can't be created, the message says
  the reason instead of "Try again," the button reads "Creating the log file..." while it works,
  and a computer whose Downloads folder can't be found gets the file in Sift's own folder.
- **The log's Detailed setting no longer writes database statements with their values** (a file's
  name, a folder, the words of a search) into the log.
- **Download and install closes Sift for the installer.** Sift quits itself once the installer
  opens, so the installer's "Sift is running" page no longer appears.
- **A face scan whose models go missing mid-way waits for them**, as when the models are being
  downloaded again, instead of failing three times with "the detector model has not been
  installed yet."
- **Every player is held to one bar.** The popout shows a frame 32% sooner after a press
  (154 ms to 104 ms, median) and the gap between clips is 40% shorter in order (94 ms to 57) and
  69% under Shuffle; nothing under the picture is asked for before its first frame (the panel's
  15 reads moved after it); the Theater wall opens with nothing moving; a file deleted elsewhere
  leaves the Mini player and a Theater cell immediately; hls.js runs on a worker and remuxed files
  play like direct ones.
- **A page of a wall is read once.** Browse, Next, a Filter tick and a person's page made 11
  reads and now make 4 (64% fewer); the pager shows only a page that has landed whole.
- **Sharing and hiding settle faster.** A share's permission check costs 83% less per file,
  taking back a grant 74% less, and only the files whose answer moved are counted again; the
  People wall reads 55% fewer steps and every other wall 24 to 34% fewer.
- **The passes' "still to do" numbers are exact at every announcement**, kept by the database
  itself (99.99% fewer steps while nothing moves), and the Tasks screen's time estimates are read
  from stored prices (99.5% fewer steps; the jobs page makes 52% fewer statements).
- **A person's, a Site's or a tag's page draws its numbers once.** The History tab's number
  comes from the thread itself, beside the strip (a Site's strip costs 99% fewer steps); a
  collection's and a person's header never show a stand-in name, letter or count; a page's wall
  no longer takes in a namesake's files.
- **Renaming a folder inside Sift no longer leaves a ghost folder behind** that refused the
  rename back; a move the database refuses is put back on disk; a folder row made again takes
  back its files.
- **Activity names a re-index of some files for what it does** ("Updating the search index").
  Other minor UI improvements.
- **The desktop app connected to a library on another computer now says when its own copy is
  behind.** It compared the library's computer with the newest release and said "This is the newest
  version" while the copy in front of you was older. The line now reads "Sift 0.2.1 is available for
  this copy," and Download and install updates this computer.
- **Sift no longer stalls for minutes while faces are grouped, matched or imported.** The counts
  behind the walls and the Filter panel were moved once for every face a pass touched, so one
  regroup held every other write in the app for 18 minutes on a library of 81,000 faces; they now
  move once per write (a regroup of 300 groups 1,415 ms to 134, a match of 735 faces 1,392 ms to
  124 on a copy of a real library), and the database says in the log whenever a write holds the
  others for over a quarter of a second, so a stall can never again pass unseen.
- **Sharing a folder of thousands of files answers on the press**; the counts follow within
  seconds. A share of 30,831 copies went from 3.5 s to 1.7 s on a library of one million files.
- **A JPEG carrying two orientation records is read the way a browser reads it**, stored and drawn
  upright; the ones already stored are read again at the next start.
- **A Theater cell given a filter that excludes a folder with a space in its name played nothing**
  ("Nothing here matches what this cell is set to"); it plays the rest now, and a folder, tag, Site
  or person whose name begins with a minus can be filtered on.
- **Ctrl + an arrow moves to the next or previous file on a picture and a GIF**, as it did on a
  video, in the full-size view and the corner panel.
- **The benchmark says which step it is on and about how long is left**, timed from how long each
  step took the last time it ran on this device ("About 2 minutes left"), and its round count
  includes the step back between the two quickest, so it never says "6 of up to 5".
- **App History and the Organize board stay quick while Generate runs.** A page of History reads
  the marks each act keeps rather than the whole record (89% fewer database steps on a record of
  40,000 acts), and the board no longer re-surveys every queue for each picture made.
- **`Settings > Maintenance` and `Settings > Smart Search` open from kept counts**: 99.98% and 99.96%
  fewer database steps on a library of 101,616 files (0.4 s to 9 ms and 0.36 s to 10 ms).

## 0.2.1 - 2026-10-06

### What changed for you

**Crashes and logs**

- **Sift no longer stops when a model library can't load.** On some computers, turning on face
  recognition or Smart Search ended Sift at every start. The models now load only in a process of
  their own, so a failure there leaves Sift running and the screen says why.
- **The installer carries Microsoft's C++ runtime,** so Sift no longer depends on the copy a
  computer happens to have.
- **If Sift keeps stopping, the dialog says what's wrong and what to do.** It shows the exit code,
  what that code usually means and the last start's lines. It offers Start without them, which
  holds face recognition, Smart Search and watermark reading off for that start, and Download log.
- **Setup is offered only when your library's folder can't be found,** such as a drive that isn't
  plugged in. The dialog names the folder, and no choice there moves or replaces a library.
- **Download log saves every log whole** as one zip, whatever the screen is filtered to, with
  personal details removed. It saved at most 500 lines. It works even when Sift can't start, and
  more is removed: a name with spaces in a path, a whole cookie header, a tunnel's own address and
  the address of any device that opened Sift.
- **The app's own log stays small:** one file per start, 8 MB at most in all. It had no limit.
- **A model download that fails says why** and what to check. It uses the proxy set in Windows,
  removes a damaged partial download, and two presses make one download.

**Players**

- **Every player bar keeps all its controls.** The repeat control, Previous, Play, Next and Shuffle
  stand in that order on every bar. A grayed-out control says why when you point at it.
- **The Mini player and the Audio player move on at the end of a clip.** They replayed the same clip
  before. Like the popout, they now get the next file ready while one plays.
- **A picture you open stays put** under Play through until you press Play, Next or Previous. It
  moved on after 2 seconds.
- **The Remote has the same five controls,** with Back 5 seconds and Forward 5 seconds above them.

**Theater**

- **The wall uses the room the bars leave.** On a full-screen Center stage 1x3 the previews grew
  from 148 px to 212 px tall (43%). Cells ease with the bars, and a portrait cell stops 8 px above
  the bottom bar, where it ran about 100 px under it.
- **A cell takes its video's shape** even when the video's size isn't stored yet. Three portrait
  videos in a full-screen 1x3 went from 201 px to 607 px wide each.
- **1x2 (P) and 1x2 (L).** Layouts offers two cells side by side or two stacked, and pointing at
  either says Portrait or Landscape.
- **Layout Presets are now Saved Layouts,** saved through a dialog that shows the whole wall and
  what isn't kept. Renaming a Center stage Saved Layout no longer fails.
- **Pick up where you left off survives a reload,** bringing back each cell's file, paused. A
  preview comes up on a double-click, and its menu gains Close the strip.
- **Full screen no longer jumps.** Entering or leaving it, each cell moves one way to its new
  place. The largest move the wrong way was 53 px and is now under 2 px.
- **The keyboard reaches Theater's bar.** Tab brings the bars up and goes into them, and B brings
  them back as well as sending them away.
- **Nine cells fit a narrow window.** When the bar can't fit every cell number, they fold into one
  press that names the cell it's on and opens the numbers as a menu. At 900 wide with 9 cells,
  three pairs of controls overlapped; now none do.

**Search, filters and the top bar**

- **The top bar's center holds still.** Filter, Sort by and the search box stay centered as the
  window gets smaller, where they drifted up to 104 px. When room runs out, the tile size moves to
  a Tile size press on the row under the bar.
- **Has and No in the Filter panel.** Six columns start with a pair such as Has tags and No tags,
  and a pressed chip now stays where it is. On 101,619 files the People column's count went from
  about 0.12 s to 0.21 s.
- **More ways to sort, and quicker.** Browse adds Favorites first and Highest rated. People, Sites,
  Tags and the other walls, and their pages' tabs, add Largest, Smallest, Longest and Shortest in
  total. On 101,619 files, Highest O count's first page went from 0.75 s to 0.13 s (83% less).
- **A search box on every tab** of a person's, Site's, tag's, collection's, Photo Set's or song's
  page. A collection now pages past its first 200 files.
- **A collection's Files tab has Sort by,** with pinned files first, like every wall. Move earlier
  and Move later are gone, and an order arranged by hand in 0.2.0 isn't kept.
- **The pager keeps your place** when files arrive, and Previous page returns to the page you left.
  The last page is never one lone row.
- **Saved filters go with what they name.** Deleting the last thing a saved filter names deletes the
  filter too, and History says so.
- **Clearer words.** The search box's suggestions say where each is set instead of showing a long
  ID. An empty wall says what emptied it, such as "No files match these filters."

**People and faces**

- **Export carries the people waiting for a matching face,** with no models downloaded. On one
  library the file went from 150 people to 657. Anyone marked Kept local or Don't swap stays out.
- **Two libraries' files no longer replace each other,** because each carries its own library's ID.
  Sift 0.2.0 can't read a file exported by this version.
- **A folder import's report lists the files** behind each reason.

**Importing, Activity and the benchmark**

- **Every folder you add is counted right away,** without waiting for another folder's read. Nine
  folders on a network share were all counted 24 seconds after they were added. In 0.2.0 that took
  71 to 136 minutes. Until all are counted, Activity says "Not known until every folder is counted."
- **A folder added while another is being read is read once.** It was scanned three times, so each
  new file was read twice.
- **Time left is closer to the truth.** It takes in the files the scan hasn't read yet, and prices a
  new batch apart from older work. The Scan row counts a folder's whole total from the start. A
  two-minute batch read "About 1 to 3 hours" and now reads a few minutes. A fresh library gets a
  floor from the benchmark, such as "At least 6 hours".
- **A folder that stops answering is one finding.** One moved away after 9 of its 100 files were
  read had 91 refused one by one; now 1 is, and nothing in it is marked missing. The Scan row says
  the scan failed and why.
- **The benchmark measures what Sift uses:** previews on your GPU, each installed model, and every
  drive and share. It runs its picks together for half a minute, and can give each share a number
  measured for it.
- **A new library's files start arriving after about a minute.** The first folder waits only for a
  short first measure. The full benchmark runs later by itself, once Sift has nothing to do and
  nobody has used the device for 10 minutes, and it gives way when you press something.
- **The full benchmark ends within 5 minutes,** on a busy computer too. Each step has its share of
  the time and stops early rather than run over, and a setting from a step cut short is only
  suggested. It pauses your waiting tasks and says so, and Cancel keeps your last result.
- **A big first import is searchable sooner.** While a folder is still being read, reading its
  files comes first. On a 1,220-file folder on a network share every file was read 269 seconds
  after the count, where it took 1,068 (75% sooner).
- **No task reads as further along than the scan.** Identify and Smart Search counted files the
  scan hadn't read as done: on a half-read library of 94,268 files Identify said 188,532 of
  188,538 and now says 84,543 of 188,440. The settings lines for Faces, Smart Search and
  watermarks say how many files are waiting to be scanned beside what's left to do.
- **A share's number the benchmark measured the same isn't suggested back to Automatic.**
- **Time left holds steady.** It prices what's left as work over your computer's workers and
  shows a range that counts down, moving only when the truth has moved. On seven recorded imports
  the rows whose range held the real finish through every third of their life went from 3 of 21
  to 12 of 21, and the Scan row's words changed 5 times an hour where they changed 91. A row that
  has stopped says "Waiting for other work." A finished run's Report says how often its time left
  was right.
- **A tool that can't start says why.** Its task fails with "A tool Sift runs couldn't start,
  because a file it needs was in use or missing." where it said "no detail".
- **Eco mode has a name.** While you're working, Sift is in eco mode and the leaf says so. A new
  setting, Use less system resources while other programs are busy, adds that reason too: it's off
  until you turn it on and works on Windows only. The leaf is then dimmed and says what is busy.
  A video playing in Sift on any device, or Theater open, is a reason too, and in the desktop
  app's client mode the leaf says it's the device running Sift.
- **A press for the full amount shows immediately.** During a big import the leaf went gray and could
  take seconds to change.
- **Activity's totals leave out files whose folder you removed.** On 101,619 files, that makes the
  library's count take 9.3 ms where it took 1.8 ms.

**Settings and docs**

- **Documentation in Settings** holds every page of the docs with its pictures, offline and for the
  version you run. It makes Sift about 4.6 MB bigger. A screen reader can step through its
  headings, each has a Copy link press, and on the docs site a heading's link now copies itself.
- **Backup and restore saves as you go.** Save a backup spins from the moment you press it, where
  nothing showed for about 38 seconds. A second window shows a save that is going.
- **Picking a Download folder anywhere saves it** as the default, and the choosers list only folders
  Sift can write to.
- **In the desktop app, an admin sees an update waiting** as a button in the title bar.
- **History names a tunnel,** never its ID. Renaming a song no longer marks its files as edited: all
  50 files of a song were marked.
- **The first-visit hints are gone.**
- **Other minor UI improvements.**

**Privacy and guests**

- **Locking Hidden stops a Hidden clip everywhere immediately.** The Audio player and the Mini player
  went on showing and playing one after Hide hidden items, and so did a Theater wall in the corner.
  Each now lets go immediately, in every tab, and comes back when you unlock.
- **A Site set to go through a tunnel now gets everything for a download through that tunnel.** The
  link's first check went out from your own connection, once per download, and so did the lookup
  of the Site's name. The reads for the creator, the picture and the music now keep the same route.
- **A guest's search no longer hints at files they can't see.** A word matching such files made the
  search slower. Words, names, and filters on people, tags and other things are now matched only
  against what the guest may see.
- **What that costs.** A guest who may see half of a 100,000-file library waits about a quarter of a
  second the first time they search a word. Their Closest match lists newest first.
- **Smart Search and Similar to this rank only what you may see.** A guest, or an admin while Hidden
  was locked, could get an empty page. A guest's first search by meaning takes about half a second.
- **History and pages no longer name things a guest isn't shown,** a Site or a folder included. A
  guest is no longer offered presses that would be refused, such as Remove from this collection.
  Only you can read your saved filter's name in History.
- **Has and No follow Hidden.** While Hidden is locked and shows locked tiles, a file whose only tag
  is hidden no longer counts under Has tags.

### For people who build Sift

- **A function's branches are held as its length is.** The code-shape ratchet records each
  function's cyclomatic complexity over 10 in Python or 20 in TypeScript. A recorded number may only
  fall.
- **A release refuses a commit whose hosted suite isn't green.** `scripts/release.py --publish`
  names the commit and the run it found. A new release is made as a draft with its files, then
  published.
- **Every library inside a shipped program is named.** `bin/THIRD-PARTY-NOTICES.txt` lists all 262
  with their version, source and license. A signed build refuses while any lacks one.
- **Building the HEIF wheel yourself.** Anywhere but the computer that builds Sift's releases, add
  `--wheel-by-contents` to `scripts/fetch_vendor.py`. A seeded wheel is used only when it matches
  the pinned digest.
- **The server never imports the model runtime or the tokenizer.** Both load only in the model
  process, and a gate walks every import from the server's entry point to hold that.
- **A release carries the newest C++ runtime the build machine has.** It refuses one older than
  the toolset any bundled library was linked with, and names the library.
- **`python -I -m sift.logbundle` makes the redacted log archive** with the standard library alone.
  `GET /api/logs/archive` replaces `POST /api/logs/redacted`.
- **A collection's items take `add` and `remove` only,** and their GET takes `sort`. The catalog is
  at version 91: the stored position is dropped.
- **The client build reads the docs.** `npm run build`, `dev` and `prepare` turn the docs site's
  pages into the client's Documentation. A page the reader doesn't understand stops the build. It
  needs Node 22.18 or later.

## 0.2.0 - 2026-10-04

The first public release of Sift.

### What changed for you

- **Sift is open source.** Its source is public on GitHub under the AGPL-3.0 licence, where you can
  read it, report a problem or suggest a change.
- **Every release is listed here from now on.** What a release changes for you is written under its
  version, newest first, and `Settings > Updates and Info` shows the same notes when a new version
  is ready.
- **The docs have a page for every screen and every setting,** and Help says where to ask a
  question.
