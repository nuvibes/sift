---
title: Organize
description: The board where Sift's questions about your folders, faces, duplicates, usernames and shoots wait for your answer.
---

Organize is the board where Sift's questions about your library wait for your answer, one card per group of questions. To open it, click [Organize](/organize) in the sidebar.

![Organize, with its cards](../../../assets/screens/library-organize.jpg)

## The board

Every card stays on the board, with how many items wait in it and a few of them. Click **Review** on a card to open its page. Organize is meant to be empty most of the time. Only an admin sees it.

Every answer you give here is a line in your history, with its Undo. Click **Decisions**, beside the title, to open them in [Settings > Tasks and Activity > App History](/settings/tasks#activity.decisions).

## Folders

Folders holds the folders whose names look like a person, a Site or a username. Each question gives its reason, such as **The same face runs through this folder**.

- **Yes, a person** adds every file in the folder to that person, creating them if they're new.
- **Yes, a Site** makes the word a Site and adds the folder to it. Each file's person comes from the file's own name.
- **Yes, add to that username** adds the folder to that username on its Site, and to no person.
- **No, not a person**, **No, not a Site** and **No, not that username** set the name aside permanently. They change no file.
- **Someone else** names the folder as a different person, and **No, it's one person** says a Site or username folder is one person's.

Files that don't match the rest of the folder are listed under it. Deselect any you want to leave out before you answer.

**Added without asking** lists the folders whose faces or name already matched a person, so Sift added their files without asking. **Undo** on a folder takes that person off the files Sift added, and Sift won't add that folder to them again.

## Faces

Faces holds the questions about who is in your files. Sift groups the faces that look alike, and each answer teaches it that person.

**Faces to confirm** shows groups of faces that look like people you already named, the surest first. Click **Yes**, or use the arrow for **No**, **No, one at a time** or **Show me**. Type a name in **Search people** to see only that person's questions, by name or alias.

**Disagreements** lists files whose name says one person while their face is named as another. **Yes, these are** that person answers for the whole group. For one face, choose **Yes, this face is** that person, or **No, take** that person **off this file**. A correction fixes the name everywhere.

**Unnamed faces** holds groups of look-alike faces Sift can't name yet, the largest first. **Add as person** names every face in the group. Under the arrow, **Discard** stops Sift asking about the group, and **Delete** deletes the faces Sift found in it. Your files aren't touched, and you can't bring a deleted face back.

A group can look like someone from a facial fingerprints file you added in [Settings > Faces](/settings/faces). The group then offers **Create a person**, while [Settings > Faces > Create people from these fingerprints as their faces are recognized](/settings/faces#faces.people_from_files) is off.

**Discarded** lists the groups you discarded. **Restore** has Sift ask about one again.

**People Sift can recognize** lists everyone Sift has faces for, with what you confirmed and what still needs you. **Starter pictures only** and **Everyone else** split the list.

## Duplicates

**Near duplicates** shows groups of files that look alike, with the copy Sift would keep marked. Three choices at the top decide the groups. **Which copy to keep** is the rule for the copy. **How similar duplicates must be** is how alike two files must look, and a looser setting shows more pairs immediately, without comparing again. **Largest difference in length** is how far apart two videos' lengths may be.

Click **Keep this instead** to keep a file in place of Sift's choice, or **Keep all** to keep every file in a group. **Confirm this page** answers every group on the page, and **Show the ones that need you** shows only the groups no rule could decide. **Copy details** gives each duplicate the details of its identical copy and deletes nothing.

**Exact duplicates** shows the same file, byte for byte, in more than one place. Choose the copy to keep with **Keep this instead**, then **Delete this copy**, or **Delete the extra copies on this page**. Deleting frees the disk space permanently, and the copy you keep keeps everything recorded about it.

The same three choices are in [Settings > Maintenance > Which copy to keep](/settings/maintenance#dedup.keep), [Settings > Maintenance > How similar duplicates must be](/settings/maintenance#dedup.level) and [Settings > Maintenance > Largest difference in length](/settings/maintenance#dedup.max_duration_gap_seconds).

## Usernames to assign

Usernames to assign lists the usernames Sift couldn't give a person, because two people share the name or nobody has it yet. Click **Choose person** to name who posts under a username, or **Open the files** to look at them first.

## Shoots

Shoots holds runs of one creator's photos that look like one shoot and are in no Photo Set. **Create Photo Set** makes one from the shoot. The arrow offers **Create with a name**, **Discard**, and **Name the rest** where some photos have no person yet.

## Music

The Music card counts the files whose music Sift hasn't fingerprinted yet. Its **Review** opens the task that does it, in [Settings > Tasks and Activity](/settings/tasks#tasks.music.when).

## Files a stash-box recognized

This card appears after you set up a stash-box in [Settings > Stash-boxes](/settings/stash-boxes).

**Matches to review** holds what a stash-box found for each file where the match wasn't certain. Each match shows how sure it is, such as **Exact fingerprint** or **Looks the same, length agrees**, with the stash-box's details beside yours. For each field, choose **Keep** for yours or **Use** for the stash-box's. **Apply to** saves the chosen matches, and **Discard** sets them aside. Nothing is saved until you confirm, and Auto-enrich adds exact matches without asking.

**Enriched by a stash-box** lists every person, Site and tag linked to a stash-box, with **See them in Browse** for the files. To remove a link, open the record.

**Names with more than one entry** lists names a stash-box has several entries for. Click **Choose** on a name to pick the right one.

## Enriched from filenames

Enriched from filenames lists the files Sift added to a username because their names hold a Site's username, post or ID, grouped by username. A username shows where a file came from, not who is in it, so no person is named. Click **Open these files** to check a group, and choose **No, take these files back** from the arrow to undo one.

## Quarantined and skipped files

**Quarantine** holds downloads whose bytes weren't the file the page promised, and files you uploaded, dropped or pasted that aren't a picture or a video. They stay until you delete them, or until [Settings > Maintenance > Delete quarantined files after](/settings/maintenance#quarantine.keep_days) runs out. A delete here is permanent.

**Skipped** lists files in your folders that Sift can't import, and files you removed from Sift, with the reason. They stay where they are. Select one or several and click **Try again** to include them in the next scan.
