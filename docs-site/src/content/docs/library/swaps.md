---
title: Swaps
description: Send files to another Sift, receive some, or both, straight between the two devices.
---

A swap sends files straight from one Sift to another, with no website in between. To open it, click **Add** at the top of [Browse](/browse), then the two arrows at the end of the panel. Only an admin can swap.

Both devices need a recent enough Sift. If one is too old, nothing is sent, and the screen tells you which side needs to update.

## What you need

A swap never uses your own connection. Each side goes through a tunnel, added under [Settings > Sites and Tunnels > Tunnels](/settings/sites#sites.tunnels):

- **The side that starts the swap** needs a tunnel made on a P2P VPN server with port forwarding on. With Proton VPN, choose a P2P VPN server when you create the WireGuard configuration, and turn on **NAT-PMP (Port Forwarding)** before you create it. A configuration made without it can't start a swap, and the row beside it tells you so.
- **The side that joins** needs any working tunnel.

Use a different configuration on each device. Two devices on the same one push each other off the VPN server.

## Start a swap

1. Open **Swap**, then press the files, people, Sites, tags, Collections, Photo Sets and songs to send. Press one again to remove it.
2. Choose **Send**, or **Exchange** if they send you files too.
3. Choose the **Tunnel**, and click **Start**.
4. Send the token Sift gives you to the other person, in a chat you trust. It works for a day.

To receive without offering anything, choose **Receive** and then **Start the swap instead**. They join with your token and choose what to send.

## Join a swap

If they started it, open **Swap** and choose **Receive**. Paste the token they sent you, choose the folder for the files you receive and your **Tunnel**, then click **Join**. For an exchange, choose **Exchange** and then **Join their exchange instead**.

## Compare the code

Once both devices are connected, each screen shows a code. Read it to each other on the chat the token went through, or in a call.

If the codes are the same, you both click **They match**. No offer is shown, and no file is sent, until both of you have. If they differ, another device has the token: click **They don't match**, and start again with a new token.

## Choose what to take

The offer lists their files, and you tick the ones you want. Sift marks the files you already have, and tells you when the drive doesn't have room for what you ticked.

If the connection drops, the swap carries on from where it stopped once both sides are back. **Try again now** doesn't wait for the next attempt.

When it's done, the receipt lists the files you received and any that failed. **Undo this swap** deletes the files it brought, from your library and from your disk.

## What the other side learns

- They see every file you offer, and the people, Site, Username and song it's filed under.
- Nothing in [Hidden](/library/hidden/#what-hidden-holds) is ever offered. Nothing marked **Don't swap** is either.
- They can work out which of the files they offered you already have. A Hidden file you already have is sent again instead, so they can't tell.
- They see the VPN server's address, never yours.
- Where a photo or video was taken is removed from what you send. Your own file isn't changed.
- Facial fingerprints go only if you choose them. They let the other Sift recognize the same people.
