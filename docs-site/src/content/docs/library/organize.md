---
title: Organize
description: Review folders, faces, duplicates and usernames that need your input.
---

Organize is where you review decisions that need your input, such as duplicate files, unnamed faces and folders named after a Person. To open it, click [Organize](/organize) in the sidebar.

![Organize, with its cards](../../../assets/screens/library-organize.jpg)

## The board

Each card shows how many items need a decision. Click **Review** to open it. If there's nothing to review, the card is empty. Only admins can see Organize.

You can undo your decisions at any time. Click **Decisions** beside the title to see them in [Settings > Tasks and Activity > App History](/settings/tasks#activity.decisions).

## Folders

Folders whose names Sift thinks could be a Person, a Site or a username. Each one shows why Sift suggested it, such as **The same face appears throughout this folder**.

- **Yes, a person** adds every file in the folder to that Person. Sift creates the Person if they're new.
- **Yes, a Site** adds the folder to that Site. Sift uses each filename to find the Person.
- **Yes, add to that username** adds the folder to that username on its Site, but not to a Person.
- **No, not a person**, **No, not a Site** and **No, not that username** permanently discard the suggestion. This doesn't change your files.
- **Someone else** adds the folder to a different Person. Use **No, it's one person** if Sift thinks the folder is a Site or username but it's a Person.

Files that don't match the rest of the folder have their own list. Deselect any files you want to leave out before you answer.

**Added without asking** shows folders Sift added automatically because it already recognized the Person. Click **Undo** to remove the Person from those files. Sift won't add that folder to them again.

## Faces

Make decisions about files Sift has processed using facial recognition. Sift groups similar faces together, and gets better at recognizing someone each time you answer.

**Needs your input** shows faces Sift thinks belong to People you've already named, with the best matches first. Click **Yes**, or click the arrow for **No**, **No, one at a time** or **Show these faces**. Use **Search people** to only see one Person.

**Unnamed faces** shows groups of similar faces that Sift doesn't recognize, with the largest first. Click **Add as person** to name everyone in the group. Click the arrow for **Discard**, which hides the group, or **Delete**, which permanently deletes the faces in it. Neither option changes your files. The number on the Faces card doesn't include these groups.

If a group matches someone from a facial fingerprints file you added in [Settings > Faces](/settings/faces), you can choose **Create a person**. This only appears while [Settings > Faces > Create people from these fingerprints as their faces are recognized](/settings/faces#faces.people_from_files) is off.

Use **Small groups** to see groups with fewer than five faces, and **Discarded groups** to see the ones you discarded. **Restore** moves a discarded group back to the list.

**People** shows everyone Sift can recognize, with the number of recognized faces and faces that need your input. Click a Person to see their faces. To fix mistakes, select the wrong faces and click the button that starts with **Not**, followed by their name. Use **Starter pictures only** and **Everyone else** to filter the list.

## Duplicates

Manage duplicate files. **Near duplicates** shows groups of similar files and marks the copy Sift suggests keeping. Use the three options at the top to change the results. **Which copy to keep** sets how Sift chooses the best copy. **How similar duplicates must be** sets how similar two files need to look. **Largest difference in length** sets how much the length of two videos can differ.

Click **Keep this one instead** to choose a different copy, or **Keep all** to keep every file in the group. **Delete other copies** deletes the rest of the group, and **Delete other copies on this page** does this for every group on the page. **Show groups that need your input** only shows groups where Sift couldn't choose a copy. **Copy details** copies details such as Tags and ratings to the other copies without deleting anything.

**Exact duplicates** shows identical files that you have in more than one location. Click **Keep this one instead** to choose which copy to keep, then **Delete this copy**. The button at the top deletes every extra copy on the page. This permanently deletes the extra copies from your disk, and the copy you keep doesn't lose any details.

You can also change these options in [Settings > Maintenance > Which copy to keep](/settings/maintenance#dedup.keep), [Settings > Maintenance > How similar duplicates must be](/settings/maintenance#dedup.level) and [Settings > Maintenance > Largest difference in length](/settings/maintenance#dedup.max_duration_gap_seconds).

## Usernames to assign

Usernames that aren't assigned to a Person yet, either because two People share the name or because nobody has it. Click **Choose person** to assign one, or **Open the files** to look at its files first.

## Music

Use music recognition to match Songs to your files. The card shows how many files Sift hasn't processed yet. Click **Review** to open the task in [Settings > Tasks and Activity](/settings/tasks#tasks.music.when).

## Files a stash-box recognized

This card appears after you add a stash-box in [Settings > Stash-boxes](/settings/stash-boxes).

**Matches to review** shows possible matches from your stash-boxes. Each one shows how confident the match is, such as **Exact fingerprint** or **Looks the same and is about as long**. Compare the stash-box's details with yours, and choose **Keep** or **Use** for each field. Click **Apply to** to save the matches you selected, or **Discard** to ignore them. Auto-enrich applies exact matches automatically, so they don't appear here.

**Enriched by a stash-box** shows every Person, Site and Tag linked to a stash-box. Click **See them in Browse** to see their files. To remove a link, open the Person, Site or Tag.

**Names with more than one entry** shows names that match several stash-box entries. Click **Choose** to select the correct one.

## Enriched from filenames

Enriched from filenames shows files Sift assigned to a username based on the filename. Sift only uses the filename to find the username, not who is in the file. Click **Open these files** to check them. If they're wrong, click the arrow and choose **No, remove from this username**.

## Quarantined and skipped files

**Quarantine** shows downloads and uploads that turned out not to be a picture or video. Sift keeps these files until you delete them, or for the number of days in [Settings > Maintenance > Delete quarantined files after](/settings/maintenance#quarantine.keep_days). Deleting a file here is permanent.

**Skipped** shows files in your folders that Sift couldn't import and files you removed from Sift, with the reason for each. Sift doesn't move or delete them. To include files in the next scan, select them and click **Try again**.
