Use Backup and restore to save your library to one file before a big change, to restore a backup, or to import another library. To open it, go to [Settings > Backup and restore](/settings/backup).

A backup holds your Sift library, not your media files, so backing those up is up to you. **More about this** says what is in it and how it comes back.

![The Backup and restore pane in Settings](../../../assets/screens/settings-backup.jpg)

## On this pane

The pane draws these groups, in this order:

- <a id="backup.now"></a>**Save a backup now**: **Save a backup** saves your whole library as one file in the backup folder. Sift never deletes it by itself.
- <a id="backup.automatic"></a>**Automatic backups**: <a id="tasks.backup.when"></a>**When to run** sets how often and at what time of day. Under it, **Daily backups kept**, **Weekly backups kept** and **Monthly backups kept** set how many days, weeks and months keep their newest automatic backup. Each kept backup is a whole backup. A day or week with no backup doesn't count toward the figure. **Newest backups always kept** keeps that many of the newest whatever their day. Raising a figure saves immediately. Lowering one first lists the backups it would delete and their size, and nothing is deleted until you press **Delete**. The same When is on the backup's row in [Settings > Tasks and Activity](/settings/tasks).
- <a id="backup.restore"></a>**Restore from a backup**: **Choose a backup file** goes back to an earlier copy of your library, which replaces what's in Sift now. Your media files aren't touched.
- <a id="backup.import_library"></a>**Import a library**: a library from Stash or from a file, as a second library of its own. Opening and creating libraries is in [Settings > General](/settings/general#general.libraries).

## Rows the pane draws by hand

- <a id="backup.kept"></a>**Backups kept now**: the automatic backups the figures keep, each with why: Daily, Weekly, Monthly or Newest.
- <a id="backup.unmarked"></a>**Backups Sift leaves alone**: backups you saved, and backups from an unknown library. **Delete** deletes one.
- <a id="backup.stash"></a>**Migrate from Stash**: **Choose** picks Stash's database, and **Read the database** reads a copy. Nothing changes until you press **Import**.
- <a id="backup.import"></a>**Import a database file**: **Choose a file** makes a backup or a Sift database into a new library of its own.
