Use Sites and Tunnels to give Sift your browser's cookies for a Site, or to send a Site's downloads through a WireGuard tunnel. To open it, go to [Settings > Sites and Tunnels](/settings/sites).

![The Sites and Tunnels pane in Settings](../../../assets/screens/settings-sites.jpg)

## On this pane

The pane draws these groups, in this order:

- <a id="sites.cookies"></a>**Cookies**: the cookies your browser already holds for a Site, so Sift can download what the Site shows only when you're signed in. **Edit cookies** adds, replaces or deletes them.
- <a id="sites.tunnels"></a>**Tunnels**: your WireGuard tunnels. **Import a tunnel** takes a `.conf` file from your provider: drop it, or **Choose a file**, give it a **Name**, and choose **Import tunnel**.
- <a id="sites.routing"></a>**Site tunnels**: which tunnel each Site uses. **Default for every Site** is what a Site uses when you haven't chosen. Once you have a tunnel, each Site has its own row under it, five at first, to set one Site apart.
- <a id="sites.supported"></a>**Supported Sites**: every Site Sift recognizes a link from, and how well each works, five at first. **Show 5 more** adds five, and each press after it adds as many as are listed.

## What the Supported Sites marks mean

- **Supported**: tested and working.
- **Routing only**: not officially supported, but usually works through a tunnel you added.
- **One link at a time**: a single link works, but not a whole profile or channel.
- **Required**: nothing downloads until cookies are added.
- **Sometimes required**: public files download without cookies, and other files need cookies.
- **Not required**: everything downloads without cookies.

## Which providers work

Sift needs a WireGuard configuration, the `.conf` file your VPN provider gives you.

- **Proton VPN**: works with Sift. Each configuration is for one VPN server, so import one for each country you want.
- **Other providers**: untested, but one that gives you a WireGuard configuration may work.
- **A provider that works only through its own app**: doesn't work with Sift.

## Split tunneling

Proton VPN's app can put only the apps you choose through the VPN, which it calls split tunneling. It works on a whole app, so you can't choose for one Site.

Many downloads run in a separate program, and Proton VPN's app may not cover it. Sift can't see that VPN, so it doesn't stop a download when the VPN is off.

A tunnel you import here avoids both problems. A Site set to a tunnel that isn't connected doesn't download at all.
