Use Sites and Tunnels to give Sift your browser's cookies for a Site, or to send a Site's downloads through a WireGuard tunnel. To open it, go to [Settings > Sites and Tunnels](/settings/sites).

![The Sites and Tunnels pane in Settings](../../../assets/screens/settings-sites.jpg)

## On this pane

The pane draws these groups, in this order:

- <a id="sites.cookies"></a>**Cookies**: the cookies your browser already holds for a Site, so Sift can download what the Site shows only when you're signed in. **Edit cookies** adds, replaces or deletes them.
- <a id="sites.tunnels"></a>**Tunnels**: your WireGuard tunnels. **Import a tunnel** takes a `.conf` file from your provider: drop it, or **Choose a file**, give it a **Name**, and choose **Import tunnel**.
- <a id="sites.routing"></a>**Site tunnels**: which tunnel each Site uses. **Default for every Site** is what a Site uses when you haven't chosen. Once you have a tunnel, each Site has its own row under it, five at a time, to set one Site apart.
- <a id="sites.supported"></a>**Supported Sites**: every Site Sift recognizes a link from, and how well each works, five at a time. **Show 5 more** brings the next five.

## What the Supported Sites marks mean

- **Supported**: tested and working.
- **Routing only**: not officially supported, but usually works through a tunnel you added.
- **One link at a time**: a single link works, but not a whole profile or channel.
- **Required**: nothing downloads until cookies are added.
- **Partial**: public content downloads without cookies, and some needs them.
- **Not required**: everything downloads without cookies.
