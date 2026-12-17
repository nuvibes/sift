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

## Swap again

Beside Start and Join, **Swap** lists the devices you've swapped with, newest first. The rest are under [Settings > Swaps](/settings/swaps#swaps.partners), where each row has the same button.

**Swap again** starts a swap the way your last one with that device went. It picks the same direction, people, Sites, tags, Collections, Photo Sets and saved filter. Files you picked one by one aren't picked again. If something is missing, such as the tunnel or the folder, Sift opens Start on that direction for you to finish.

The swap is for that device only. Sift checks that it's the same device before it sends anything about your library. Any other device that tries the token is refused, and your screen tells you. You still send a new token each time, because a token works once. Forgetting a device takes it off the list, and a swap waiting for it takes nobody.

## Join a swap

If they started it, open **Swap** and choose **Receive**. Paste the token they sent you, choose the folder for the files you receive and your **Tunnel**, then click **Join**. For an exchange, choose **Exchange** and then **Join their exchange instead**.

## Compare the code

Once both devices are connected, each screen shows a code. Read it to each other on the chat the token went through, or in a call.

If the codes are the same, you both click **They match**. No offer is shown, and no file is sent, until both of you have. If they differ, another device has the token: click **They don't match**, and start again with a new token.

## Choose what to take

The offer lists their files, and you tick the ones you want. Sift marks the files you already have, and tells you when the drive doesn't have room for what you ticked.

- **You have this one**: the very same file is already here. It can't be ticked.
- **You have one that looks the same**: a file here looks like it, but may not be it. It starts unticked; tick it to take it anyway.

Sometimes a swap ends before a file you received whole is added. The next swap with that device always takes that file again.

If the connection drops, the swap carries on from where it stopped once both sides are back. **Try again now** doesn't wait for the next attempt.

## While it runs, and when it ends

The side that sends sees how many files it sent and, beside them, how many the other side has accepted. A file is sent once the other side has it whole, and accepted once it's in their library. The swap is finished only when every file is accepted.

**End the swap** on either side stops the files still on their way. Every file already received whole is still added to the library before the swap ends, and the screen says so while it does. Only a file that was part-way through is left out; a later swap with the same device picks it up where it stopped. If Sift is closed, or the disk is full, the files not added yet wait in the same way.

After a swap, the token box on **Join** is empty again, because a token joins one swap. If you paste a token from a swap that has ended, you're told so.

## Read the receipt or undo a swap

When it's done, the receipt lists the files you received and any that failed. **Undo this swap** deletes the files it brought, from your library and from your disk, and what it left part-way. Sift first stops its own work on those files, such as creating a thumbnail. If a file is in use, it tries again for a few seconds. When everything the swap brought is gone, so is its folder, and the people, Usernames and Sites only it created.

Undo removes only a file the swap's own record names. A file you put in the swap's folder yourself stays, and so does one that was already in your library before the swap. A file you moved out of the folder stays where you moved it. One you changed since it came stays as you changed it. The receipt shows how many were kept.

Every swap that has ended is listed under [Settings > Swaps](/settings/swaps#swaps.past), newest first, each with its receipt and its Undo.

## What the other side learns

- They see every file you offer, and the people, Site, Username and song it's filed under.
- Nothing in [Hidden](/library/hidden/#what-hidden-holds) is ever offered. Nothing marked **Don't swap** is either.
- They can work out which of the files they offered you already have. A Hidden file you already have is sent again instead, so they can't tell.
- They see the VPN server's address, never yours.
- Where a photo or video was taken is removed from what you send. Your own file isn't changed.
- Facial fingerprints go only if you choose them. They let the other Sift recognize the same people.
