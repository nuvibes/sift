---
title: Sift on your phone or another computer
description: Open your library from a phone, a tablet or another computer on your network.
sidebar:
  order: 5
---

Sift opens in a browser on any device on your home network, and in the Sift app on another computer. To let other devices in, turn on [Settings > Privacy and Security > Share this library on your network](/settings/privacy#privacy.network_sharing) in the Sift app on the computer running Sift.

![Sift on a phone, with the bar of Browse, Library, Remote, Downloads and More along the bottom](../../../assets/screens/get-started-sift-on-your-phone.jpg)

Everyone signs in with a username and password, and a guest sees only what you share with them. The connection on your network isn't encrypted, so use it on a network you trust. For an encrypted connection, reach the computer running Sift through a VPN into your home network.

## Share your library

1. In the Sift app on the computer running Sift, open [Settings > Privacy and Security](/settings/privacy).
2. Under **Reaching Sift**, turn on **Share this library on your network**. Sift restarts, which takes a few seconds.
3. Click **Open the firewall port**, and allow the prompt Windows shows.
4. Under **Address**, click **Copy**.

**Network sharing** is in the Sift app only, because it changes how Sift starts. Sift opens only its own port, and only on private networks.

## When another device can't connect

Windows Firewall blocks other devices without a message, so the other device waits and then gives up. That looks like a wrong address, and the firewall is almost always the reason. After you click **Open the firewall port**, Settings shows **Windows lets your other devices reach Sift**.

If Windows treats your network as public, the firewall rule doesn't apply there. Mark your own network as private in Windows. Otherwise, click **Open port on public networks**, which lets any device on that network try to reach Sift.

If the button can't change the firewall, open Windows PowerShell as administrator on the computer running Sift and run:

```powershell
New-NetFirewallRule -DisplayName "Sift" -Direction Inbound -LocalPort 5171 -Protocol TCP -Action Allow -Profile Private -RemoteAddress LocalSubnet
```

Uninstalling Sift removes the rule, after the same Windows prompt. To remove the rule yourself, run `Remove-NetFirewallRule -DisplayName "Sift"` the same way.

## Your phone or tablet

Open the address you copied in your phone's browser, and sign in. On a phone, the bar along the bottom holds **Browse**, **Library** for the screens in the sidebar, and **Downloads** for an admin. **More** holds Settings and signing out. **Remote** controls a video or a Theater wall open in the Sift app on the computer running Sift.

## Another computer

On another Windows computer, [install Sift](/get-started/install-sift/#run-the-installer) and choose **Another device** when it asks how Sift runs. On **Which computer is your library on?**, paste the address and click **Connect**. The window opens the library on the other computer, and remembers the address for next time.

Settings in that window shows **Firewall** for the computer running Sift. Its **Open the firewall port** button shows the Windows prompt on the computer running Sift, and you approve it there.
