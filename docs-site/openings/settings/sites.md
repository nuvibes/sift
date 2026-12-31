Store cookies for Sites that need them for downloads, or set up a tunnel. To open these settings, go to [Settings > Sites and Tunnels](/settings/sites).

![The Sites and Tunnels pane in Settings](../../../assets/screens/settings-sites.jpg)

## On this page

- <a id="sites.cookies"></a>**Cookies**: add your browser's cookies so Sift can download from Sites that need them. Click **Edit cookies** to add, replace or delete them.
- <a id="sites.tunnels"></a>**Tunnels**: click **Import a tunnel** to add a WireGuard configuration file (`.conf`) from your VPN provider. Drop the file or click **Choose a file**, enter a **Name** and click **Import tunnel**. Click **Check** to see the IP address a Site sees when Sift downloads through that tunnel. The check contacts api.ipify.org, an outside service, only through the tunnel and never using your own IP address. Sift doesn't save the answer.
- <a id="sites.routing"></a>**Site tunnels**: choose which tunnel each Site uses. **Default for every Site** applies to every Site you haven't set yourself.
- <a id="sites.supported"></a>**Supported Sites**: see every Site Sift supports and how well it works. Click **Show 5 more** to see more of them.

## What the Supported Sites labels mean

- **Supported**: tested and working.
- **Routing only**: not officially supported, but usually works using a tunnel.
- **One link at a time**: you can download single links, but not a whole profile or channel.
- **Required**: you need to add cookies to download anything.
- **Sometimes required**: you can download public files without cookies, but other files need them.
- **Not required**: you can download everything without cookies.

## Supported providers

Sift supports any VPN provider that gives you a WireGuard configuration file (`.conf`).

- **Proton VPN**: tested and working. Each configuration file is for one VPN server, so import one for each country you want to use.
- **Other providers**: not tested, but they may work if they give you a WireGuard configuration file.
- **Providers that only work through their own app**: not supported.

## Split tunneling

Proton VPN's app has a feature called split tunneling, which only sends the apps you choose through the VPN. You can't use it to choose individual Sites.

Sift downloads many files using separate programs, which Proton VPN's app may not include. Sift also can't tell whether Proton VPN is connected, so downloads continue without it.

Importing a tunnel into Sift avoids both problems. If a Site's tunnel isn't connected, downloads from that Site don't start.
