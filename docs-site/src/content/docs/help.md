---
title: Help
description: Where to get help with Sift and how to report a bug.
---

You can ask questions and report bugs on GitHub, or ask for help on [Sift's Discord]({{discord}}). To see what other people have reported, open [Sift's issues](https://github.com/nuvibes/sift/issues).

## Ask a question or report a bug

Search the existing issues first, because someone may have already reported the same problem. If you can't find it, open a new issue and describe what you did, what you expected to happen and what happened instead. Bug reports that include the steps to reproduce the problem get fixed fastest.

Never report a security problem in a public issue. [SECURITY.md](https://github.com/nuvibes/sift/blob/main/SECURITY.md#report-a-vulnerability) explains how to report it privately.

## Add the log to a bug report

Sift's log is a record of everything Sift does. Check it first when something goes wrong. To open it, go to [Settings > Tasks and Activity > Logs](/settings/tasks#activity.log).

1. Click **Download log**. Sift saves the full log as a .zip file with your personal details and secrets removed.
2. Attach the .zip file to your issue.

In the Sift app, the .zip file contains the logs for this device. If your library is on another computer, download the log on the computer running Sift too.

> **Note:** **Copy for a bug report** copies the lines on screen without removing your personal details. Check for private information before you post them publicly.

## If Sift keeps stopping

If Sift crashes several times in a row, or crashes while starting, the Sift app shows the exit code and what usually causes it. You can then choose from these options:

- **Start with those features off**: starts Sift with facial recognition, Smart Search and watermark recognition turned off. This only applies once and doesn't change your settings.
- **Download log**: saves a redacted log without starting Sift and shows you where the file is. Attach it to your issue.
- **Quit**: closes Sift.

If Sift can't find your library, for example because its drive isn't connected, Sift shows the missing folder and these options instead:

- **Start again**: tries the same folder again. Connect the drive first.
- **Choose another folder**: selects the folder your library is in now. If the folder doesn't contain a library, Sift creates a new, empty one. Your old library doesn't change.
- **Download log** and **Quit**: the same as above.

## Discord

Ask questions and get help from other people who use Sift on [Sift's Discord]({{discord}}).
