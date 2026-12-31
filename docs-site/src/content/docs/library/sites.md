---
title: Sites
description: See the Sites your files came from, and manage their usernames and connections.
---

Sites shows every Site your files came from, such as Instagram or TikTok. To open it, click [Sites](/sites) in the sidebar.

![Sites, with four Sites and their logos from the demo library](../../../assets/screens/library-sites.jpg)

Sift downloads from Sites using yt-dlp and gallery-dl. You can set a Site to use a WireGuard tunnel instead of your own IP address.

## The Sites wall

Each card shows the Site's logo, number of files and total size. Icons show how many People, Photo Sets, Collections and Tags its files have.

Sift comes with logos for hundreds of Sites. It never downloads logos from the Sites themselves, so they can't tell that you have their files. If Sift doesn't have a logo, the card shows the Site's first letter until you choose a picture.

Use **Search Sites** to find a Site by its name or an alias. Click **Add Site** to create a Site with a name and an optional picture.

You can sort by **Newest first**, **Oldest first**, **Recently edited**, **Name A-Z**, **Name Z-A**, **Most files**, **Fewest files**, **Favorites first** and **Highest rated**. **Largest in total**, **Smallest in total**, **Longest in total** and **Shortest in total** use the combined size or length of a Site's files.

**Filter** works the same way as on [People](/library/people/#the-people-wall). It also has **Network**, the network a Site belongs to, and **Usernames**, whether the Site has any.

## A Site's menu on the wall

Right-click a card, or select several, to open the menu. It has the same options as a Person's menu on [People](/library/people/#a-persons-menu-on-the-wall). These include **Add to**, **Rename**, **Auto-enrich**, **Enrich**, and **Don't enrich** or **Allow enrichment**. You can also use **Don't swap** or **Allow swapping**, **Hide** or **Unhide**, and **Share**. **Add to filter** shows the Site's files on Browse and keeps the filters you're already using. If you selected several, **Add any of your selection** finds files from at least one of them. **Add all of your selection** finds files from all of them. **Delete** removes the Site from your files but doesn't delete the files or People.

## A Site's page

A Site's page shows its logo or cover, how many files and People it has, and **Created by**. For example, **Created by Sift, from a mirror folder** means Sift found the Site on a folder named after a username, such as `cassialynn (Instagram)`.

Click **More** to see all of its details, or **Edit** to change them. **Part of** shows the network the Site belongs to, and **Stash-boxes** shows the stash-box entries linked to it.

A Site has these tabs: **Files**, **Photo Sets**, **Loops**, **Sites**, **People**, **Tags**, **Collections**, **Music** and **History**. If the Site is a network, **Sites** shows the Sites that belong to it.

## Usernames

A username belongs to one Site, so the same name on two Sites counts as two usernames. Usernames appear on the Site's **People** tab under the Person they belong to, such as **junopellerin posted 6 files**. Usernames that don't belong to anyone yet come after the People.

When you download from a Site, Sift also adds the username that posted the file. Use [Settings > Downloads > Add creators you download to People](/settings/downloads#download.people_from_usernames) to choose whether Sift also creates a Person for it.

## Options

**Options** at the top of the page has the stash-box options, **Don't swap**, **Edit sharing**, **Delete** and **Merge into&hellip;**. Merging moves the Site's files, usernames, aliases and links to the Site you choose, along with any Sites that belong to it. You can't undo this.

## Tunnels and cookies

Every Site uses your own IP address unless you select a tunnel for it. Import a WireGuard tunnel in [Settings > Sites and Tunnels > Tunnels](/settings/sites#sites.tunnels). Then choose which Sites use it in [Settings > Sites and Tunnels > Site tunnels](/settings/sites#sites.routing).

> **Note:** When you set a Site to use a tunnel, Sift never falls back to your own IP address. If the tunnel isn't connected, downloads from that Site don't start.

Some Sites only show their files when you sign in. To download from them, add your browser's cookies in [Settings > Sites and Tunnels > Cookies](/settings/sites#sites.cookies). To see which Sites you can download from and what each one needs, open [Settings > Sites and Tunnels > Supported Sites](/settings/sites#sites.supported).
