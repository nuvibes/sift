Choose when each task runs, and see what Sift is working on. To open this page, go to [Settings > Tasks and Activity](/settings/tasks).

![The Tasks and Activity pane in Settings](../../../assets/screens/settings-tasks.jpg)

## The tabs

- **Tasks** shows every task with its status, progress, time left, last run and schedule. The **Task Queue** below it shows every individual run. Tasks show **Calculating** until Sift finishes counting the files in your folders.
- <a id="activity.history"></a>**App History** shows everything you and Sift did in your library, with the most recent first. Click a name to open it.
- <a id="activity.log"></a>**Logs** shows a detailed record of what Sift did. Start here if something goes wrong.

## On the Tasks tab

- <a id="tasks.activity"></a>**Run all**, **Pause all**, **Resume all** and **Cancel all**: control every task at the same time. Each button shows how many it applies to. If some tasks can't start, **Run all** shows which ones and why. **Cancel all** shows you the list and asks you to confirm.
- **A task's row**: point at the icon beside a task's name, or tap it, to see what the task does. Expand the row to see its parts, what it's waiting for and how its last run ended. Tasks that are **Blocked** or **Failed**, or that have failed files, expand automatically. Click **See each one and why** to see the failed files. You can use **Pause** and **Cancel** on any task in progress or in the queue. The three dots have **When to run**, **Parts to run**, **Run during quiet hours**, **Dry run** and **Settings**, depending on the task.
- **When to run**: choose **As files are imported**, **On a schedule**, **During quiet hours** or **Only when you press Run now**, depending on the task.
- <a id="tasks.stages"></a>**Import tasks**: Scan, Generate, Fingerprint and Identify. Sift runs these on each file you import, in this order.
- <a id="importing.scan-stage"></a>**Scan**: finds new, changed and deleted files in your library folders.
- <a id="importing.generate-stage"></a>**Generate**: creates thumbnails, hover previews and scrubber strips. **Fingerprint** runs at the same time.
- <a id="importing.identify-stage"></a>**Identify**: runs facial recognition, processes files for Smart Search and reads watermarks. You can turn each one on or off in its own settings.
- <a id="tasks.others"></a>**Other tasks**: tasks for your whole library, such as finding duplicates and creating backups, along with downloads, video conversions and Swaps.
- <a id="tasks.queue"></a>**Task Queue**: shows every run, with 20 on each page. Use the tabs to filter by status and **Type** to filter by task. The three dots let you retry failed runs, resume or clear canceled ones, and show more rows on screen.
- <a id="tasks.quiet-hours"></a>**Quiet hours**: a time frame when you're not using the computer running Sift, so tasks can run without affecting you. Tasks set to run during quiet hours pause when they end. Click **Edit** to change the hours.
- **Folder-specific import settings**: shows how many library folders have their own settings. Click **Open Folders** to change them.
- **Other settings**: task settings that don't belong to a task above.

## On the App History tab

- **Show**: choose **Everything**, or **Decisions** to only see decisions you can **Undo**.
- **Type**: filter by the type of item.
- **Action**: filter by what happened.
- **Undo** and **Undo all**: undo one decision, or every decision you made at the same time.
- **Show report**: see how many files a task processed, how long it took and which device it used. Click **Copy report** to copy it.
- <a id="activity.decisions"></a>**Decisions**: decisions you made on Organize, and files Sift added automatically.
- <a id="activity.saved"></a>**Saved to a device**: copies of files that someone saved to their own device.
- <a id="activity.runs"></a>**How long tasks take**: how long each task took to process your library.

## Recording something slow

- <a id="activity.recorder"></a>To find out why something is slow, use **Record something slow** at the bottom of the **Logs** tab. Click **Start**, do what was slow, then click **Stop**. The top bar shows **Recording** and **Stop** the whole time. Recordings stop automatically after 5 minutes.
- Record on the device where you noticed the problem. A recording from another device can't show problems with your network or browser.
- **What was slow** shows each cause, how much time it added, and a link to the setting that changes it. **At the same time** means something else was running but may not be the cause. If Sift can't find the cause, it tells you how to record again.
- **Save as a file** saves the recording without filenames, folders, titles or addresses. Sift keeps your last 10 recordings under **Earlier recordings**.

## Reading and saving the log

The most recent lines are at the top.

- **Show**: choose the minimum severity to show: **Critical**, **Error**, **Warning**, **Info** or **Debug**.
- **Filter the log**: only show lines that contain the words you type.
- **Refresh**: load the most recent lines.
- **Copy for a bug report**: copy the lines on screen without removing your personal details. Check for private information before you post them publicly.
- **Download log**: save the full log as a .zip file with your personal details and secrets removed. In the Sift app, this also includes the app's own log. The line under it reads **Download redacted log**. Attach this file to bug reports.
