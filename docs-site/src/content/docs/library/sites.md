---
title: Sites
description: A card and a page for each Site your files came from, with its usernames, its people and how it connects.
---

Sites holds a card for each Site your files came from, such as Instagram or TikTok, and a page with everything filed under it. To open it, click [Sites](/sites) in the sidebar.

![Sites, with four Sites and their logos from the demo library](../../../assets/screens/library-sites.jpg)

Sift downloads from a Site with yt-dlp and gallery-dl. A Site can download through a WireGuard tunnel instead of your own connection.

## The Sites wall

Each card shows the Site's logo, how many files came from it and how much room those take. Its marks count the people, Photo Sets, Collections and tags its files are in.

The logos come from a pack that ships with Sift, with one for each of hundreds of Sites, found by the Site's address. Sift never downloads a logo from a Site while you use it, so drawing this wall tells no Site what is in your library. A Site the pack doesn't have shows its first letter until you choose a picture.

**Search Sites** finds a Site by its name or any of its aliases. **Add Site** creates a Site with a name and an optional picture.

**Sort by** offers **Newest first**, **Oldest first**, **Recently edited**, **Name A-Z**, **Name Z-A**, **Most files**, **Fewest files**, **Favorites first** and **Highest rated**. Four more add up every file under each Site: **Largest in total**, **Smallest in total**, **Longest in total** and **Shortest in total**.

**Filter** works as it does on [People](/library/people/#the-people-wall). The Sites' own columns include **Network**, the network a Site belongs to, and **Usernames**, whether the Site has any.

## A Site's menu on the wall

Right-click a card, or select several, to open the menu. It has the same rows as a person's menu on [People](/library/people/#a-persons-menu-on-the-wall). **Add to filter** opens Browse on the files, keeping any filter you already have. With several picked, **Add any of your selection** finds files with at least one, and **Add all of your selection** files with every one. **Add to**, **Rename**, **Auto-enrich**, **Enrich**, **Don't enrich** or **Allow enrichment**, **Don't swap** or **Allow swapping**, **Hide** or **Unhide**, and **Share** work as they do there. **Delete** forgets the Site and where its files came from, and the people and the files stay.

## A Site's page

The page opens with the Site's logo or cover, how many files and people it has, and **Created by**. **Created by Sift, from a mirror folder** means Sift created the Site from a folder named for one username on it, such as `cassialynn (Instagram)`.

**More** opens the whole record, and **Edit** turns it into a form. **Part of** names the network the Site belongs to, and **Stash-boxes** the stash-box entries it's linked to.

The tabs are **Files**, **Photo Sets**, **Loops**, **Sites**, **People**, **Tags**, **Collections**, **Music** and **History**. **Sites** shows the Sites that are part of this one, when it's a network.

## Usernames

A username is a person's name on one Site, so the same name on two Sites is two usernames. A username has no page of its own. It stands on its Site's **People** tab, under the person it belongs to, with a line such as **junopellerin posted 6 files**. A username that belongs to nobody yet stands as a card of its own after the people.

When you download from a Site, Sift adds the username in the link too. [Settings > Downloads > Add creators you download to People](/settings/downloads#download.people_from_usernames) decides whether Sift also creates a person for that username.

## Options

**Options** at the top of a Site's page holds the stash-box rows, **Don't swap**, **Edit sharing** and **Delete**, as on the wall, and **Merge into&hellip;**. A merge moves the Site's files, usernames, aliases and links into the Site you pick, with the Sites published under it. You can't undo a merge.

## Tunnels and cookies

A download from a Site uses your own connection unless you choose a tunnel for that Site. Import a WireGuard tunnel in [Settings > Sites and Tunnels > Tunnels](/settings/sites#sites.tunnels). Then choose which Sites use it in [Settings > Sites and Tunnels > Site tunnels](/settings/sites#sites.routing).

> **Note:** A Site set to a tunnel that isn't connected doesn't download at all. Sift never falls back to your own connection.

Some Sites show their files only when you're signed in. Add the cookies your browser holds for that Site in [Settings > Sites and Tunnels > Cookies](/settings/sites#sites.cookies). [Settings > Sites and Tunnels > Supported Sites](/settings/sites#sites.supported) lists the Sites Sift recognizes and what each one needs.
