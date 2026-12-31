---
title: Sift on your phone or another computer
description: Use Sift on your phone, tablet or another computer on your network.
sidebar:
  order: 5
---

You can use Sift in a browser on any device on your network, or in the Sift app on another computer. To allow this, turn on [Settings > Privacy and Security > Share this library on your network](/settings/privacy#privacy.network_sharing) in the Sift app on the computer running Sift.

![Sift on a phone, with the bar of Browse, Library, Remote, Downloads and More along the bottom](../../../assets/screens/get-started-sift-on-your-phone.jpg)

Everyone signs in with a username and password, and guests can only see what you share with them. Sift doesn't encrypt connections on your network, so only turn this on for a network you trust. For an encrypted connection, use a VPN to connect to your home network.

## Share your library

1. In the Sift app on the computer running Sift, open [Settings > Privacy and Security](/settings/privacy).
2. Under **Reaching Sift**, turn on **Share this library on your network**. This restarts Sift, which takes a few seconds.
3. Click **Open the firewall port**, and click **Yes** when Windows asks for permission.
4. Under **Address**, click **Copy**.

**Network sharing** is only available in the Sift app, because it changes how Sift starts. Sift only opens the port it uses, and only on private networks.

## When another device can't connect

Windows Firewall blocks other devices without showing a message, so the other device tries to connect until it times out. If this happens, the firewall is the most likely cause. After you click **Open the firewall port**, Settings shows **Windows lets your other devices reach Sift**.

The firewall rule doesn't apply if Windows has your network set to public. If it's your own network, change it to private in Windows. You can also click **Open port on public networks**, but this lets any device on a public network try to connect to Sift.

If the button can't change the firewall, open Windows PowerShell as administrator on the computer running Sift and run this command:

```powershell
New-NetFirewallRule -DisplayName "Sift" -Direction Inbound -LocalPort 5171 -Protocol TCP -Action Allow -Profile Private -RemoteAddress LocalSubnet
```

Uninstalling Sift also removes this rule. To remove it yourself, run `Remove-NetFirewallRule -DisplayName "Sift"` in Windows PowerShell as administrator.

## Your phone or tablet

Open the address you copied in your phone's browser and sign in. The bar at the bottom has **Browse**, **Library** for the other pages, and **Downloads** if you're an admin. Settings and signing out are under **More**. Use **Remote** to control a video or Theater playing in the Sift app on the computer running Sift.

## Another computer

On the other Windows computer, [install Sift](/get-started/install-sift/#run-the-installer) and choose **Another device** during setup. On **Which computer is your library on?**, paste the address and click **Connect**. Sift remembers the address for next time.

You can also open the firewall port from the other computer. In Settings, go to **Firewall** and click **Open the firewall port**. Windows then asks for permission on the computer running Sift.
