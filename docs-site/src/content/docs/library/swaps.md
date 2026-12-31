---
title: Swaps
description: Send files to or receive files from another person's Sift.
---

Use a Swap to send files to another person's Sift, receive files from it, or both. To start, click **Add** at the top of [Browse](/browse), then the two arrows at the end of the panel. Only admins can swap files.

Files go directly from one Sift to the other, without a website in between. If one person's version of Sift is too old, Sift shows which one needs to update.

## What you need

Swaps never use your own IP address. Each person needs a tunnel in [Settings > Sites and Tunnels > Tunnels](/settings/sites#sites.tunnels):

- **The person who starts the Swap** needs a tunnel to a P2P VPN server with port forwarding turned on. If you use Proton VPN, choose a P2P VPN server and turn on **NAT-PMP (Port Forwarding)** before you create the WireGuard configuration. You can't add port forwarding to an existing configuration.
- **The person who joins** can use any working tunnel, including one from a free VPN plan.

To choose which tunnel Sift selects for you, set your [Settings > Swaps > Default tunnel](/settings/swaps#swaps.default_tunnel).

Use a different WireGuard configuration on each device. If two devices use the same one, they keep disconnecting each other.

## Start a swap

1. Open **Swap**, then choose files, People, Sites, Tags, Collections, Photo Sets or Songs to send.
2. Choose **Send**, or **Exchange** if you both want to send files.
3. Choose a **Tunnel** and click **Start**.
4. Send the token to the other person using a chat you trust. The token expires after a day.

If you only want to receive files, choose **Receive**, then **Start the swap instead**. The other person joins with your token and chooses what to send.

## Swap again

The [Swaps](/swap) page shows the devices you've swapped with, with the most recent first. Each one has a **Swap again** button. Click its three dots for **Rename** and **Forget**.

**Swap again** starts a Swap with the same settings as your last one with that device. This includes the direction, People, Sites, Tags, Collections, Photo Sets and saved filter, but not files you chose individually. If something from last time isn't available, such as the tunnel or folder, you can choose another one.

Only that device can join the Swap. Sift checks the device before sharing anything about your library, and tells you if a different device tries to use the token. You still need to send a new token to the other person each time. If you forget a device, it can't join a Swap that's waiting for it.

## Join a swap

If the other person started the Swap, open **Swap** and choose **Receive**. Paste their token, choose a folder for the files and a **Tunnel**, then click **Join the swap**. If you both want to send files, choose **Exchange**, then **Join an exchange instead**.

## Compare the code

After both devices connect, you each see a code. Compare the codes in your chat or on a call.

If the codes are the same, both of you click **They match**. Sift doesn't share anything until you both do. If the codes are different, someone else has the token. Click **They don't match** and start again with a new token.

## Choose what to take

You can see the other person's files and select the ones you want. Sift warns you if your drive doesn't have enough space. **You already have this file** means you have an identical file, so you can't select it. **You have a file that looks the same** means you have a similar file, so Sift doesn't select it by default.

If a Swap ends before Sift can add a file you received, Sift adds it the next time you swap with that device.

If either of you loses connection, the Swap continues from where it stopped after you both reconnect. Click **Try again now** to retry immediately.

## While it runs, and when it ends

The person sending can see how many files they sent and how many the other person's Sift added to its library. The Swap finishes after Sift adds every file.

Either person can click **End the swap** at any time. Sift adds the files that finished transferring and stops the rest. If a file was partly transferred, it continues from where it stopped the next time you swap with that device. If Sift closes or your disk is full, Sift adds the remaining files later.

You can only use a token once, so you need a new one for each Swap.

## Read the receipt or undo a swap

When a Swap ends, the receipt shows the files you received and any that failed. **Undo this swap** permanently deletes the files you received from your library and your disk. It also deletes the People, usernames and Sites that the Swap created, along with the Swap's folder if it's empty.

Undo only deletes files from that Swap. It keeps files that were already in your library and files you added to the Swap's folder yourself. It also keeps files you moved or changed after the Swap. The receipt shows how many files it kept.

To review previous Swaps, open **Past swaps** on the [Swaps](/swap) page. Click **Show receipt** to see what you received, or to use **Undo this swap**.

## What the other side learns

- They can see every file you offer, and its People, Site, username and Song.
- They can't see files in [Hidden](/library/hidden/#what-hidden-holds) or anything you marked **Don't swap**.
- They can tell which of the files they offered you already have. They can't tell if you have one of them in Hidden, because Sift receives that file again.
- They can see your VPN server's IP address, but not your own.
- Sift removes the GPS location from the photos and videos you send. This doesn't change your own files.
- Sift only sends facial fingerprints if you choose to. The other person's Sift can then recognize the same People.
