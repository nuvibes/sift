# Security

This page explains how to report a vulnerability, what Sift protects against, and how to verify a
download.

## Report a vulnerability

Report vulnerabilities privately, never as a public issue. Use GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository: open the **Security** tab and click **Report a vulnerability**. Only the
maintainers can read the thread it opens.

Include the version, what an attacker can do, and the simplest way to reproduce it. A short proof of
concept helps. Don't include passwords, keys or media from a real library.

You'll get a reply within a week. If the maintainers confirm the problem, they'll tell you when the
fix is due and credit you in the advisory, unless you ask them not to. Only test against a Sift you
run yourself.

## What Sift protects

Sift is a server a person runs for themselves and the people they invite. It holds files a person
may not want seen, the keys to their Sites and tunnels, and the computer it runs on. The threat
model in one page:

| Who | What they can reach | What Sift keeps from them |
|---|---|---|
| Anyone on the internet | Nothing, unless the admin exposes Sift behind a proxy | Every route needs a signed-in User. Sift slows sign-in per name and never locks it |
| Anyone on the same network | The sign-in page, after the admin turns on network sharing | The same. The connection is plain HTTP, so it's for a network you trust |
| A User who isn't an admin | What an admin shared with them | Every other file, folder and record, and any sign that a Hidden file exists |
| An admin | The whole library, except what's Hidden | Hidden files until they unlock Hidden |
| A web page, link or media file | Whatever Sift does with it | Running a command, reading a file, or reaching the computer through it |
| Another device in a swap | Only after both people compare the swap's code | Every file nobody picked to send |

### In scope

Anything that lets one person reach what their sign-in may not, or reach the computer running Sift:

- Signing in, sessions, passwords and the Hidden PIN.
- Hidden: reading a Hidden file, or learning that one exists.
- Sharing: reading, writing or listing something no share covers.
- Reaching a file outside the folders an admin gave Sift, or Sift changing a file nobody confirmed.
- Running a command, reading a file or making a request on Sift's behalf from something a person
  supplied: a link, a file name, a media file, a setting.
- Tunnels: a download leaving by the wrong route, or a tunnel's key becoming readable.
- The desktop app, where a page that isn't Sift reaches the computer through it, or an update
  installs without a valid signature.
- Swap, where a device nobody paired reads or sends files.
- Anything that sends a file's fingerprint, name or picture to a stash-box or AcoustID when the
  admin hasn't turned that lookup on.
- A flaw in a tool Sift ships (ffmpeg, the downloaders, the image libraries, the desktop app's
  browser), when something a person supplies can make Sift hand it the input that triggers it.

### Not in scope

- An admin changing the library or its settings. That's what the admin role is for.
- Denial of service by asking Sift for a lot of the work it exists to do, such as a large scan or a
  long transcode.
- An attack that needs an attacker already on the computer, or already holding an admin's password
  and sign-in code. What a guest can reach beyond what an admin shared with them is always in scope.
- A flood large enough to fill the network or the proxy in front of Sift.
- A scanner's finding with no working attack behind it.

## How to run Sift

- **On one Windows computer.** The server Sift starts listens on `127.0.0.1` only, until the admin
  turns on **Share this library on your network**, which serves plain HTTP to that network.
- **Changing your files only when asked.** A scan only reads. Moving, renaming and deleting are
  presses a person confirms.
- **Behind a tunnel or a proxy when it faces the internet.** Sift answers nothing from outside its
  network until an admin names its public address, and then only that address, over HTTPS.

From outside, Sift itself:

- limits sign-ins by the caller's address and for all callers together, before it looks at a
  password
- refuses an admin who has no sign-in code from an authenticator app, and asks for it otherwise
- asks an admin for the password again before letting anybody in, sharing more, or deleting,
  moving or renaming files
- refuses everything that reaches the computer: folders, backups, tunnels, keys, logs and settings
  for the whole of Sift

On its own network, Sift refuses a change that a page of another site sent, and reads no request
body past 1 MB unless the route takes an upload and the request carries a signed-in session.

### How Sift tells outside from home

Sift treats a request as coming from outside when any one of these is true:

- it arrives on the port Sift keeps for a tunnel or proxy, which is the port after its own (5172
  by default). Nothing written on the request changes this.
- it carries a proxy's header (`X-Forwarded-For`, `Forwarded`, `X-Real-IP`, `CF-Connecting-IP`,
  `Via` and the like)
- it names Sift's public address as its host, or a browser marks it as coming from a page there
- it comes straight from an address that isn't on this network

**A proxy that adds no header and replaces the host makes every stranger look like they're at
home.** A bare nginx `proxy_pass` does both by default, and so does a raw TCP forward (`ssh -R`,
`netsh portproxy`, a `tcp://` tunnel), where the caller writes the host themselves. Through such a
proxy a stranger gets the limits, sign-in code and password checks of somebody at home, and a script
can claim to be anybody. Sift refuses a browser's own sign-in through it, because the browser names
the public page, but that doesn't stop a script.

Run the proxy on the same computer and point it at port 5172, so every request it carries counts
as coming from outside whatever the proxy writes. Have it pass on the host and the caller's address
as well. Point nothing else at that port. A minimal nginx example:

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

To check, sign in from outside, for example from a phone with Wi-Fi turned off. Sift asks an admin
with an authenticator app for its code, and refuses an admin without one. If you get in on the
password alone, the proxy is hiding where you are. Fix it before you give anybody else the address.

## Saved Cookies and a forgotten password

Sift encrypts a Site's saved Cookies with a key locked with the password of the User who saved
them. Sift stores that password nowhere, so somebody holding a backup file still needs it. Anyone
with the file can guess a weak password offline, with no limit on tries, so a backup is only as safe
as the admin's password. Keep backups where you keep other private files.

You reset a forgotten password on the computer running Sift, which nobody on the internet can
reach. Quit Sift, then run this in a Command Prompt:

```bat
"%LOCALAPPDATA%\Programs\Sift\resources\runtime\python.exe" -m sift.slices.auth.admin_cli reset-password
```

From a source checkout, run `uv run sift-admin reset-password`. The reset keeps your library and
deletes that User's saved Cookies, because nothing can open them without the old password. The
command says so and asks before it changes anything.

## If you think someone has access to your Sift

1. Change the admin's password. This signs the admin out everywhere.
2. Sign everyone out, and change the password of any User you're not sure about.
3. Open **Where you're signed in**, and remove any invites and sign-in codes you don't recognize.
4. Check the security lines in Settings, **Logs**. Sift logs the first request it refuses from outside
   your network immediately, then a count every minute for each caller.
5. If you restore a backup from before this happened, its sessions, passwords and invites come back
   too. Repeat steps 1 and 2 afterwards.

## Supported versions

Only the most recent release gets security fixes. Sift notifies you when a new version is available.

## Verifying a release

Every installer comes with a `.sha256` file holding its SHA-256, a `.manifest.json` naming its
version, file name and SHA-256, and a [minisign](https://jedisct1.github.io/minisign/) signature
(`.minisig`) over each of those two. The desktop app carries the public key too:

```
untrusted comment: minisign public key CC723BD80C70FB26
RWQm+3AM2DtyzCk6rdK/3lnoHwbSpaaIvkUnzyyx5eioE8OlcHsjM1RP
```

To check a download by hand, save the key as `sift.pub` beside the three files and run:

```sh
minisign -Vm Sift-<version>-x64-setup.exe.sha256 -p sift.pub
```

Then compare the installer's SHA-256 with the one in the verified file. Sift checks the signed
manifest and the SHA-256 before it runs an update, and refuses a release that isn't newer than the
one running.

The installer itself has no Windows code signature, so Windows doesn't check who published it and
may warn that the publisher is unknown. The minisign check above is what tells you it's a real
release.

### If somebody took the GitHub account

Somebody holding the account that publishes Sift could replace the installer and its checksums on
the releases page, hide a release, or change the notes Sift shows. They couldn't make an installed
copy update itself to their build, because an update runs only with a valid signature from the key
above, and GitHub doesn't hold that key. A first-time download is the exposed case, so check the signature by
hand before installing.

## The checks on every change

This isn't a claim that Sift is secure. It's what a change has to get past before it's published:

- `gitleaks` over every commit, and over the whole history before every push.
- `semgrep` rules written for Sift's own rules, each with tests that it fires on a violation and
  stays quiet on the correct code.
- `pip-audit` on the locked Python packages, and `npm audit` on the browser client, the desktop
  app and the documentation site, every week as well as on changes. The npm audits fail on a high
  or critical advisory. A release ships only when these quick checks are green.
- An authorization matrix that sends every route every role, and a browser run that walks a
  guest's screens for anything Sift shouldn't offer them.
