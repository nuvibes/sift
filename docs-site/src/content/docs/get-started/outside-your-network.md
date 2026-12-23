---
title: Sift from outside your network
description: Put Sift on a web address of your own, safely, and invite guests to it.
sidebar:
  order: 6
---

Sift answers nobody outside your network until you give it a public address. Set one in [Settings > Privacy and Security](/settings/privacy), under **Public address**. People then reach Sift through a tunnel or a proxy that you set up, and guests see only what you share with them.

Anyone on the internet can reach a public address, so finish every step here before you share it.

## Before you start

- Choose a long password for your admin sign-in that you use nowhere else.
- Turn on sign-in codes in [Settings > Profile](/settings/profile), under **Sign-in codes**. Scan the picture with an authenticator app on your phone, and keep the backup codes somewhere safe.

Until your sign-in codes are on, your admin sign-in is refused from outside. The refusal reads the same as a wrong password.

## Set the address

1. Set up a tunnel or a proxy on the computer running Sift. The tunnel or proxy serves Sift over HTTPS and hands each request to `http://127.0.0.1:5172`. Sift keeps port 5172 for requests from outside, so point nothing else at that port. At home you open Sift on port 5171 as before.
2. In Sift on the computer running Sift, open [Settings > Privacy and Security](/settings/privacy).
3. Under **Public address**, type the address, such as `sift.example.com`.

Empty the box to close Sift to the outside immediately.

Sift limits sign-ins by the visitor's own address. Your tunnel or proxy must send that address in `X-Forwarded-For`, and `X-Forwarded-Proto: https`. A Cloudflare Tunnel sends both.

## Turn the cache off

Sift tells Cloudflare to store nothing Sift sends, so Cloudflare keeps no copy of your files. A rule in your Cloudflare account can override that. To be certain, add a rule there too, under **Caching > Cache Rules**: match the **Hostname** you gave Sift and choose **Bypass cache**.

Two things stay true with the cache off:

- **Cloudflare can read everything sent through a Cloudflare Tunnel.** Cloudflare opens the encrypted connection and creates a new one to the computer running Sift.
- **Cloudflare's terms limit video.** Its Free, Pro and Business plans don't allow [video through a tunnel's public address](https://developers.cloudflare.com/fundamentals/reference/policies-compliances/delivering-videos-with-cloudflare/). Turning the cache off doesn't change that. Cloudflare may limit or redirect your address, so read its terms and decide for yourself.

With a different proxy, turn off any cache it has.

## Invite a guest

Add a guest in [Settings > User Management](/settings/users). Then open the menu on their row, choose **Create invite link**, and click **Copy link**. Send the link privately. The link works once, for a week, and the guest chooses their own password.

A guest needs a username and a password only. Sift keeps no email address, no real name and no record of their internet address.

Create a guest for each person. People who share one guest share everything that guest has: what was watched and searched, favorites, ratings, Loops and Insights. You also can't sign one of them out alone.

If several people do share one, keep **Guests can change their own sign-in** off in [Settings > Privacy and Security](/settings/privacy), which is how it starts. None of them can then lock out the rest.

A guest sees the files you share and the names on them: people, tags, Sites, usernames and Collections. A guest never sees which folders a file is in.

## See who tried

[Settings > Privacy and Security](/settings/privacy) shows **Failed sign-ins**: how many Sift refused in the last 7 days, and how many came from outside your network. Sift warns you when a sign-in had the right password but not the code. Change that password if the sign-in wasn't yours or a guest's.

## What changes when you're away

- An admin gives a code from the authenticator app as well as the password.
- You give your password again before you add a User, change what's shared, or delete files.
- Anything that reaches the computer itself is refused: library folders, backups, tunnels, saved Cookies, logs, and settings for the whole of Sift. Change those at home.
- Your PIN works only on your local network.

## If something looks wrong

- **A guest's password got out**: open the menu on their row in [Settings > User Management](/settings/users) and choose **Sign out everywhere**. Then choose **Create invite link**, so they can set a new password.
- **You lost your phone**: sign in with a backup code, or sign in at home, where no code is needed. Then turn sign-in codes off and on again.
- **You want to close Sift to the outside**: empty **Public address**.

Sift's log notes each refused sign-in and each refused request.
