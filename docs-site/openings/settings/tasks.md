Use Tasks and Activity to run a task now, change when it runs, and find out what happened to a file. To open it, go to [Settings > Tasks and Activity](/settings/tasks).

![The Tasks and Activity pane in Settings](../../../assets/screens/settings-tasks.jpg)

## The tabs

- **Tasks**: every task, its **Edit** and its **Run now** press and its When. A When is **As files are imported**, **On a schedule**, **During quiet hours** or **Only when you press Run now**, as each task offers. Under the tasks, **Activity**: what is running and what ran, with each task's status, time left and progress, and the **Task Queue**. While a scan is still counting folders, the Scan row and every task after it show **Calculating: counting the files in your library**. When a network share holds the reading back, the Scan row names the library folders on that share. **Run now** on a bar opens that task's row.
- <a id="activity.history"></a>**App History**: everything Sift and you have done in your library, newest first. Select a name to open what it happened to.
- <a id="activity.log"></a>**Logs**: a record of what Sift did. Read it first when something goes wrong.

## On the Tasks tab

- <a id="tasks.quiet-hours"></a>**Quiet hours**: a stretch of each day when the computer running Sift is usually free. A task set to run during quiet hours waits for it to begin and pauses when it ends. **Edit** changes the hours.
- <a id="tasks.stages"></a>**Import tasks**: Scan, Generate and Identify, the three things Sift does with each file as it's imported, in the order Sift runs them. Each row shows when it runs and how many files are queued for it, and **Edit** opens the stage's settings. The count of files that failed opens them, each with the reason.
- <a id="importing.scan-stage"></a>**Scan**: finds new, changed and removed files in your library folders.
- <a id="importing.generate-stage"></a>**Generate**: creates thumbnails, hover previews, scrubber strips and fingerprints for new files.
- <a id="importing.identify-stage"></a>**Identify**: recognizes faces, describes files for Smart Search and reads watermarks. Its settings say whether each recognition feature is on, with a link to the pane where its switch is.
- **Folder-specific import settings**: says how many library folders have settings of their own. **Open Folders** goes to where they're set.
- **When other tasks run**: work Sift does for the library as a whole, such as finding duplicates and creating backups.
- <a id="tasks.activity"></a>**Activity**: what is running and what ran, under **Library tasks** and **Other tasks**. An idle task shows how many files it has left (**48 files left**), or **Up to date**. It can also show what starts them, such as pressing **Run now** or importing files. When files failed, it shows how many (**1 file failed**), which opens them. Time left shows nothing for work nothing has started. Under it the <a id="tasks.queue"></a>**Task Queue**, folded until you open it, twenty a page, with **Options** and **Type** to show one type of task. While it's folded, the number of failed runs stays in sight over it, with **Show the failed runs**.
- **Other settings**: settings filed with the tasks that belong to no task above.

## On the App History tab

- **Show**: **Everything**, or only the **Decisions**, each with its **Undo**.
- **Type**: shows only one type of thing.
- **Action**: shows only one action.
- **Undo** and **Undo all**: take back a decision, or every decision one press made, while they still can.
- **Show report**: opens a task's report, with how many files it read, how long it took and on which device. **Copy report** copies it.
- <a id="activity.decisions"></a>**Decisions**: App History showing only what was decided on Organize and what Sift filed by itself.
- <a id="activity.saved"></a>**Saved to a device**: App History showing only the copies someone saved to their own device.
- <a id="activity.runs"></a>**How long tasks take**: every task that ran over your library, from App History.

## Recording something slow

- <a id="activity.recorder"></a>**Record something slow**, under the log on the **Logs** tab: press **Start**, do the slow thing anywhere in Sift, then press **Stop**. While it records, **Recording** and its **Stop** stay in the top bar, and the recording ends by itself after 5 minutes.
- Start the recording in the browser of the device where it was slow. Sift keeps what that browser timed, so a recording started on another device can't judge the network or the page.
- **What was slow** names each cause the recording shows, with its share of the wait and a link to the setting that changes it. A cause that only happened at the same time says **At the same time**. When most of the wait has no cause in the recording, it says so and how to record it again.
- **Save as a file** saves the recording without file names, folders, titles or addresses. The last 10 recordings are kept under **Earlier recordings**.

## Reading and saving the log

The newest line is at the top. Scroll down for older ones.

- **Show**, on the **Logs** tab, sets the least serious line to show, from **Critical** through **Error**, **Warning** and **Info** to **Debug**. Each choice also shows everything more serious than it.
- **Filter the log**: shows only the lines holding the words you type.
- **Refresh**: reads the newest lines. If you've scrolled down, the lines you're reading stay where they are.
- **Copy for a bug report**: copies the lines on screen as they are, without redaction. Read the lines before you paste anywhere public.
- **Download log**: saves every log whole as one zip file, whatever the screen is filtered to, without your personal details and secrets. In the Sift app the file holds the library's log and the app's own. In a browser it holds the library's. The line under it reads **Download redacted log**. Attach this file to a bug report.
