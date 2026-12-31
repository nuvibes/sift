# Security

This page explains how to report a vulnerability, what Sift protects against, and how to verify a
download.

## Report a vulnerability

Report vulnerabilities privately, never as a public issue. Use GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository: open the **Security** tab and click **Report a vulnerability**. Only the
maintainers can read your report.

Include the version, what an attacker can do, and the simplest way to reproduce the problem. A short
proof of concept helps. Don't include passwords, keys or media from a real library.

You'll get a reply within a week. If the maintainers confirm the problem, they'll tell you when the
fix is due and credit you in the advisory, unless you ask them not to. Only test against your own
installation of Sift.

## What Sift protects

You run Sift on your own computer, for yourself and the people you invite. Sift protects files you
may not want others to see, the keys to your Sites and tunnels, and the computer it runs on. This
table is the threat model:

| Who | What they can access | What Sift protects |
|---|---|---|
| Anyone on the internet | Nothing, unless the admin makes Sift public using a proxy | Every route requires a signed-in User. Sift slows down repeated sign-ins for a username, but never locks the username out |
| Anyone on the same network | The sign-in page, after the admin turns on network sharing | The same as above. Sift doesn't encrypt this connection, so only use it on a network you trust |
| A User who isn't an admin | What an admin shared with them | Every other file, folder and record, and whether a hidden file exists |
| An admin | The whole library, except hidden files | Hidden files, until they unlock Hidden |
| A web page, link or media file | Only what Sift does with it | The computer running Sift. It can't run a command or read a file |
| Another device in a Swap | The files you offered, after both people confirm the code | Every file you didn't choose to send |

### In scope

Anything that lets someone access more than their sign-in allows, or access the computer running Sift:

- Signing in, sessions, passwords and the Hidden PIN.
- Hidden: reading a hidden file, or finding out that one exists.
- Sharing: reading, changing or listing something an admin didn't share with that User.
- Files: accessing a file outside the folders an admin added, or making Sift change a file without
  confirmation.
- Input: using a link, filename, media file or setting to make Sift run a command, read a file or send
  a request.
- Tunnels: a download that doesn't use its tunnel, or a tunnel's key that someone can read.
- Desktop app: another website accessing the computer through the app, or an update that
  installs without a valid signature.
- Swaps: a device you didn't confirm reading or sending files.
- Lookups: sending a file's fingerprint, name or picture to a stash-box or AcoustID when an admin
  hasn't turned that lookup on.
- Flaws in the tools Sift includes that someone can trigger through Sift, such as ffmpeg, the
  downloaders, the image libraries and the desktop app's browser.

### Not in scope

- An admin changing the library or its settings.
- Denial of service by giving Sift a lot of normal work, such as a large scan or a long transcode.
- An attack that requires access to the computer, or an admin's password and sign-in code. A guest
  accessing more than an admin shared with them is always in scope.
- A flood of traffic that overloads the network or the proxy in front of Sift.
- A result from a scanner without a working attack.

## How to run Sift

- **On your own computer.** Sift only accepts connections from the computer it runs on (`127.0.0.1`)
  until an admin turns on **Share this library on your network**. Connections on your network use
  plain HTTP.
- **Your files.** Scanning doesn't change your files. Sift only moves, renames or deletes files after
  you confirm it.
- **From the internet.** Use a tunnel or proxy. Sift refuses every request from outside your network
  until an admin sets a public address. It then only accepts requests to that address over HTTPS.

For requests from outside your network, Sift:

- limits sign-in attempts for each IP address and in total, before it checks a password
- requires a code from an authenticator app for admins, and refuses admins who haven't set one up
- requires the admin's password again before adding a User, sharing more, or deleting, moving or
  renaming files
- refuses changes to library folders, backups, tunnels, keys, logs and settings that apply to all of
  Sift

On your own network, Sift refuses changes sent by another website's page. It also refuses requests
larger than 1 MB, unless they're uploads from a signed-in User.

### How Sift tells outside from home

Sift treats a request as coming from outside your network if any of these are true:

- it uses the port for tunnels and proxies, which is the port after Sift's own (5172 by default).
  Nothing in the request can change this.
- it has a proxy header (`X-Forwarded-For`, `Forwarded`, `X-Real-IP`, `CF-Connecting-IP`,
  `Via` and the like)
- its host is Sift's public address, or a browser marks it as coming from a page on that address
- it comes directly from an address that isn't on your network

**If a proxy doesn't add a header and replaces the host, Sift can't tell that a request comes from
outside your network.** A basic nginx `proxy_pass` does this by default, and so does a raw TCP forward
(`ssh -R`, `netsh portproxy` or a `tcp://` tunnel). Requests through a proxy like this only get the
limits, sign-in code and password checks for your own network, and a script can claim to be anyone.
Sift still refuses sign-ins from a browser, but this doesn't stop a script.

Run the proxy on the computer running Sift and forward requests to port 5172. Sift then treats every
request from the proxy as coming from outside your network. Set the proxy to also send the host and
the visitor's IP address. Don't use this port for anything else. A minimal nginx example:

```nginx
location / {
    proxy_pass http://127.0.0.1:5172;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
}
```

To check your proxy, sign in from outside your network, for example on a phone with Wi-Fi turned off.
If you're an admin, Sift needs a code from your authenticator app, and refuses the sign-in if you
haven't set one up. If you can sign in with only your password, Sift can't tell that you're outside
your network. Fix the proxy before you give the address to anyone else.

## Saved Cookies and a forgotten password

Sift encrypts a Site's saved Cookies with the password of the User who saved them. Sift never stores
the password, so someone with a backup file still needs it. They can try to guess a weak password as
many times as they want, so a backup is only as secure as the admin's password. Store your backups with
your other private files.

You can only reset a forgotten password on the computer running Sift. Quit Sift, then run this command
in Command Prompt:

```bat
"%LOCALAPPDATA%\Programs\Sift\resources\runtime\python.exe" -m sift.slices.auth.admin_cli reset-password
```

If you run Sift from source, use `uv run sift-admin reset-password`. This doesn't change your library,
but it deletes the User's saved Cookies because Sift can't decrypt them without the old password. The
command asks you to confirm before it changes anything.

## If you think someone has access to your Sift

1. Change the admin's password. This signs the admin out on every device.
2. Sign out every User, and change the password of any User you're not sure about.
3. Open **Where you're signed in**, and remove any invites and sign-in codes you don't recognize.
4. Check the security lines in `Settings > Tasks and Activity > Logs`. Sift logs the first request it
   refuses from outside your network immediately, then the number of requests from each IP address
   every minute.
5. If you restore a backup from before this happened, you also restore its sessions, passwords and
   invites. Repeat steps 1 and 2 after you restore it.

## Supported versions

Only the most recent release gets security fixes. Sift notifies you when a new version is available.

## Verifying a release

Every installer comes with a `.sha256` file that contains its SHA-256, a `.manifest.json` file with
its version, filename and SHA-256, and a [minisign](https://jedisct1.github.io/minisign/) signature
(`.minisig`) for each of these two files. The desktop app also includes the public key:

```
untrusted comment: minisign public key CC723BD80C70FB26
RWQm+3AM2DtyzCk6rdK/3lnoHwbSpaaIvkUnzyyx5eioE8OlcHsjM1RP
```

To verify a download yourself, save the key as `sift.pub` in the same folder as the files and run:

```sh
minisign -Vm Sift-<version>-x64-setup.exe.sha256 -p sift.pub
```

Then compare the installer's SHA-256 with the one in the verified file. Sift verifies the signed
manifest and the SHA-256 before it installs an update, and only installs a newer version.

The installer doesn't have a Windows code signature, so Windows may warn you that the publisher is
unknown. Use minisign as shown above to verify that the release is real.

### If someone takes over the GitHub account

Someone with access to the GitHub account that publishes Sift could replace the installer and its
checksums on the releases page, hide a release, or change the release notes Sift shows. They couldn't
update a Sift that's already installed to their own version. Sift only installs updates with a valid
signature from the key above, and GitHub doesn't have the key. A first download doesn't have this
protection, so verify the signature yourself before you install it.

## The checks on every change

These checks don't prove that Sift is secure. Every change has to pass them before it's published:

- `gitleaks` over every commit, and over the whole history before every push.
- `semgrep` rules written for Sift, each with tests that it finds a violation and accepts correct code.
- `pip-audit` on the locked Python packages, and `npm audit` on the browser client, the desktop
  app and the documentation site, every week and on every change. The npm audits fail on a high or
  critical advisory. A release is only published after these checks pass.
- A test that tries every route as every role, and a browser test that checks a guest's screens for
  anything a guest shouldn't see.
