---
title: Swaps
description: Send files to another Sift, receive some, or both, straight between the two devices.
---

A swap sends files straight from one Sift to another, with no website in between. To open it, click **Add** at the top of [Browse](/browse), then the two arrows at the end of the panel. Only an admin can swap.

Both devices need a recent enough Sift. If one is too old, nothing is sent, and the screen shows which side needs to update.

## What you need

A swap never uses your own connection. Each side goes through a tunnel, added under [Settings > Sites and Tunnels > Tunnels](/settings/sites#sites.tunnels):

- **The side that starts the swap** needs a tunnel created on a P2P VPN server with port forwarding on. With Proton VPN, choose a P2P VPN server when you create the WireGuard configuration, and turn on **NAT-PMP (Port Forwarding)** before you create the configuration. A configuration created without NAT-PMP can't start a swap, and its row shows that.
- **The side that joins** needs any working tunnel. A free VPN plan is enough.

Use a different configuration on each device. Two devices on the same one push each other off the VPN server.

## Start a swap

1. Open **Swap**, then press the files, people, Sites, tags, Collections, Photo Sets and songs to send.
2. Choose **Send**, or **Exchange** if the other person sends you files too.
3. Choose the **Tunnel**, and click **Start**.
4. Send the token Sift gives you to the other person, in a chat you trust. It works for a day.

To receive without offering anything, choose **Receive** and then **Start the swap instead**. The other person joins with your token and chooses what to send.

## Swap again

The [Swaps](/swap#devices) page lists the devices you've swapped with, the last one you met first. Each row has a **Swap again** button, with **Rename** and **Forget** behind its three dots.

**Swap again** starts a swap the way your last one with that device went. It picks the same direction, people, Sites, tags, Collections, Photo Sets and saved filter. Files you picked one by one aren't picked again. If something is missing, such as the tunnel or the folder, Sift opens Start on that direction for you to finish.

The swap is for that device only. Sift checks that it's the same device before it sends anything about your library. Sift refuses any other device that tries the token, and shows you that it did. You still send a new token each time, because a token works once. Forgetting a device takes it off the list, and a swap waiting for it takes nobody.

## Join a swap

If the other person started the swap, open **Swap** and choose **Receive**. Paste the token you were sent, choose the folder for the files you receive and your **Tunnel**, then click **Join the swap**. For an exchange, choose **Exchange** and then **Join an exchange instead**.

## Compare the code

Once both devices are connected, each screen shows a code. Read it to each other on the chat the token went through, or in a call.

If the codes are the same, you both click **They match**. No offer is shown, and no file is sent, until both of you have. If they differ, another device has the token. Click **They don't match**, and start again with a new token.

## Choose what to take

The offer lists the other person's files, and you tick the ones you want. Sift warns you when the drive doesn't have room for what you ticked, and marks the files you already have. **You already have this file** means the very same file is already here, so you can't tick it. **You have a file that looks the same** means a file here looks like it but may not be it, so it starts unticked.

Sometimes a swap ends before a file you received whole is added. The next swap with that device always takes that file again.

If the connection drops, the swap continues from where it stopped once both sides are back. **Try again now** doesn't wait for the next attempt.

## While it runs, and when it ends

The side that sends sees how many files it sent and, beside them, how many were added to the other person's library. A file is sent once the other side has it whole. The swap is finished only when every file has been added.

**End the swap** on either side stops the files still on their way. Sift still adds every file already received whole before the swap ends, and shows that while it does. Only a file that was part-way through is left out, and a later swap with the same device picks it up where it stopped. If Sift is closed, or the disk is full, the files not added yet wait in the same way.

After a swap, the token box on **Join** is empty again, because a token joins one swap. A token from a swap that has ended is refused with the reason.

## Read the receipt or undo a swap

When it's done, the receipt lists the files you received and any that failed. **Undo this swap** deletes the files it brought, from your library and from your disk, and what it left part-way. Sift first stops its own work on those files, such as creating a thumbnail. If a file is in use, it tries again for a few seconds. When everything the swap brought is gone, so is its folder, and the people, Usernames and Sites only it created.

Undo removes only a file the swap's own record names. A file you put in the swap's folder yourself stays, and so does one that was already in your library before the swap. A file you moved out of the folder stays where you moved it. A file you changed after the swap brought it stays as you changed it. The receipt shows how many were kept.

Every swap that has ended is listed under **Past swaps** on the [Swaps](/swap#past) page, newest first. **Show receipt** opens its receipt under the row, with **Undo this swap**.

## What the other side learns

- The other person sees every file you offer, and the people, Site, Username and song it's filed under.
- Nothing in [Hidden](/library/hidden/#what-hidden-holds) is ever offered. Nothing marked **Don't swap** is either.
- The other person can work out which of the offered files you already have. A Hidden file you already have is sent again instead, so the other person can't tell.
- The other person sees the VPN server's address, never yours.
- Where a photo or video was taken is removed from what you send. Your own file isn't changed.
- Facial fingerprints go only if you choose them. They let the other Sift recognize the same people.
