---
title: Sift from outside your network
description: Set up a public address so you and your guests can use Sift from anywhere.
sidebar:
  order: 6
---

By default, nobody outside your network can open Sift. To allow it, set up a tunnel or proxy, then enter your public address in [Settings > Privacy and Security](/settings/privacy) under **Public address**. Guests can still only see what you share with them.

Anyone on the internet can open a public address, so complete every step on this page before you give it to anyone.

## Before you start

- Use a long, unique password for your admin sign-in.
- Turn on sign-in codes in [Settings > Profile](/settings/profile), under **Sign-in codes**. Scan the QR code with an authenticator app on your phone, and store your backup codes somewhere safe.

Sift refuses admin sign-ins from outside your network until you turn on sign-in codes. The message is the same as for a wrong password.

## Set the address

1. Set up a tunnel or proxy on the computer running Sift. It needs to use HTTPS and forward requests to `http://127.0.0.1:5172`. Port 5172 is only for requests from outside your network. On your own network, keep using port 5171.
2. On the computer running Sift, open [Settings > Privacy and Security](/settings/privacy).
3. Under **Public address**, enter your address, such as `sift.example.com`.

To stop access from outside your network immediately, clear the box.

Sift limits sign-in attempts by IP address. Your tunnel or proxy needs to send the visitor's IP address in `X-Forwarded-For`, and `X-Forwarded-Proto: https`. Cloudflare Tunnel sends both automatically.

## Turn the cache off

Sift tells Cloudflare not to cache your files, but a rule in your Cloudflare account can override this. To make sure nothing gets cached, open **Caching > Cache Rules** in Cloudflare. Create a rule that matches your **Hostname** and choose **Bypass cache**.

Two things still apply with the cache turned off:

- **Cloudflare can see everything you send through a Cloudflare Tunnel.** Cloudflare decrypts the connection and encrypts it again before sending it to the computer running Sift.
- **Cloudflare limits video streaming.** Its Free, Pro and Business plans don't allow [video through a tunnel's public address](https://developers.cloudflare.com/fundamentals/reference/policies-compliances/delivering-videos-with-cloudflare/), even with the cache turned off. Cloudflare may limit or redirect your address, so read its terms before you decide.

If you use a different proxy, turn off its cache too.

## Invite a guest

Add a guest in [Settings > User Management](/settings/users). Then open the menu on their row, choose **Create invite link**, and click **Copy link**. Send the link to your guest privately. The link works once and expires after a week. Your guest chooses their own password.

Guests only need a username and password. Sift doesn't store their email address, real name or IP address.

Create a separate guest account for each person. People who share a guest account also share its viewing history, searches, Favorites, ratings, Loops and Insights. You also can't sign out only one of them.

If several people do share a guest account, keep **Guests can change their own sign-in** turned off in [Settings > Privacy and Security](/settings/privacy). This is the default, and it prevents one of them from locking the others out.

Guests can see the files you share with them, along with the People, Tags, Sites, usernames and Collections on those files. They can never see which folder a file is in.

## See who tried

Under **Failed sign-ins**, [Settings > Privacy and Security](/settings/privacy) shows how many sign-ins failed in the last 7 days and how many came from outside your network. Sift warns you if someone entered the correct password but the wrong sign-in code. If it wasn't you or your guest, change that password.

## What changes when you're away

- Admins need a code from their authenticator app as well as their password.
- You need to enter your password again before you add a User, change sharing or delete files.
- You can't change library folders, backups, tunnels, saved Cookies, logs or settings that apply to all of Sift. You can only change those on your own network.
- Your PIN only works on your own network.

## If something looks wrong

- **Someone has a guest's password**: open the menu on the guest's row in [Settings > User Management](/settings/users) and choose **Sign out everywhere**. Then choose **Create invite link** so your guest can set a new password.
- **You lost your phone**: sign in with a backup code, or sign in on your own network, where you don't need a code. Then turn sign-in codes off and on again.
- **You want to stop access from outside your network**: clear **Public address**.

Sift logs every sign-in and request it refuses.
