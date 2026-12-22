// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Sites and Tunnels pane: cookies, the tunnels, and which Site uses which: its words, and
 * what somebody can type to find them. */
import { counted } from '$lib/entity/entity-counts';
import type { Searchable } from './search';

export const COPY = {
	lede: "Let Sift download from Sites that need you signed in, and send a Site's downloads through a tunnel.",
	cookies: {
		name: 'Cookies',
		help: 'Add the cookies your browser holds for a Site, and Sift can download from it.',
		lede: "Some Sites show their files only when you're signed in. Add your browser's cookies for a Site, so Sift can download from that Site.",
		row: 'Saved cookies',
		none: 'No cookies saved yet.',
		savedFor: (site: string) => `Cookies are saved for ${site}.`,
		saved: (n: number) => `Cookies are saved for ${counted(n)} Sites.`,
		edit: 'Edit cookies'
	},
	unlock: {
		name: 'Unlock your saved keys',
		help: 'Enter your password to unlock the cookies, tunnels and keys Sift has saved.'
	},
	tunnels: {
		name: 'Tunnels',
		help: "Send a Site's downloads through a tunnel, so the Site doesn't see your own IP address.",
		lede: 'Use a tunnel to hide your own IP address from a Site, or to download what the Site blocks in your region. Sift supports WireGuard tunnels.',
		noFallback:
			"A Site set to a tunnel that isn't connected doesn't download at all. Sift never falls back to your own connection.",
		states: {
			locked: 'Locked',
			finishing: 'Finishing',
			connected: 'Connected',
			notConnecting: 'Not connecting',
			off: 'Off'
		},
		/* Whether a swap can be hosted on the tunnel, as the last try to host one found: the
		   server's `can_host`, which is null until somebody tries. */
		hosting: {
			can: 'Can start a swap',
			cannot:
				"This tunnel can't start a swap, because it wasn't created on a P2P VPN server with port forwarding on.",
			untried: 'Not tried for a swap yet'
		},
		/* "P2P VPN server", not "P2P server": a VPN or proxy server keeps its word, and a bare
		   "server" is the retired word for this device. */
		hostingHelp:
			'To start a swap, you need a tunnel created on a P2P VPN server with port forwarding on. While a swap starts or ends, downloads through that tunnel pause for a moment.',
		imported: 'Tunnel imported. Turn the tunnel on to use it.',
		use: (name: string) => `Use ${name}`,
		replaceFor: (name: string) => `Replace the configuration for ${name}`,
		replaced: (name: string) => `Configuration replaced for ${name}.`,
		emptyFile: 'That file is empty. Choose the configuration file from your provider.',
		replace: 'Replace',
		deleteNamed: (name: string) => `Delete the tunnel ${name}`,
		import: 'Import a tunnel',
		drop: 'Drop a WireGuard file here',
		chooseLabel: 'Choose a WireGuard file',
		choose: 'Choose a file',
		fileFrom: 'A',
		fileRest: 'file from your provider. Nothing is uploaded until you choose Import tunnel.',
		nameLabel: 'Name',
		nameHelp: 'Name this tunnel, so you can tell it from your others.',
		configLabel: 'Configuration',
		configHelp:
			'Choose a file above or paste the configuration, which Sift encrypts and never shows again.',
		lockedFirst:
			'Unlock your saved cookies and tunnels at the top of this page first. Sift encrypts tunnels with your password, and needs the password again after each restart.',
		importButton: 'Import tunnel',
		deleteTitle: (name: string | null) =>
			name ? `Delete the tunnel ${name}?` : 'Delete this tunnel?',
		/* NOT "Sites sent through it use your own connection": the route is left pointing at the
		   deleted tunnel on purpose (`delete_tunnel`, and the routes table's own note), so those
		   Sites refuse to download until they are pointed somewhere else. */
		deleteSays:
			"The tunnel's configuration is deleted. Sites that use this tunnel stop downloading until you choose another tunnel or your own connection for them.",
		deleteConfirm: 'Delete'
	},
	routing: {
		name: 'Site tunnels',
		help: "Choose which connection each Site's downloads use.",
		nothingYet:
			"There's nothing to choose yet. Every Site uses your own connection until you import a tunnel above.",
		ownIp: 'Every Site uses your own IP address unless you choose a tunnel for it.',
		direct: 'Direct (your own connection)',
		useDefault: 'Default',
		deleted: 'Deleted tunnel',
		defaultLabel: 'Default for every Site',
		defaultHelp: "Choose what a Site uses when you haven't chosen a connection for that Site.",
		/** What Show N more counts under the Sites. */
		noun: 'Sites',
		itsDeleted: 'Tunnel deleted',
		using: (tunnel: string) => `Using ${tunnel}`,
		down: (tunnel: string) => `${tunnel} isn't connected`,
		connectionFor: (site: string) => `Connection for ${site}`
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.cookies.name,
		key: 'sites.cookies',
		section: 'sites',
		help: COPY.cookies.help,
		keywords: 'cookies login account credentials sign in authentication instagram onlyfans reddit'
	},
	{
		name: COPY.tunnels.name,
		key: 'sites.tunnels',
		section: 'sites',
		help: COPY.tunnels.help,
		keywords:
			'vpn wireguard proxy exit ip address region country geoblock swap host port forwarding p2p'
	},
	{
		name: COPY.routing.name,
		key: 'sites.routing',
		section: 'sites',
		help: COPY.routing.help,
		keywords: 'routing tunnel per site default connection vpn way out connect through'
	},
	{
		name: COPY.unlock.name,
		key: 'sites.unlock',
		section: 'sites',
		help: COPY.unlock.help,
		keywords: 'secrets locked keys cookies logins tunnels password unlock after restart'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.cookies.row,
		key: 'sites.cookies-saved',
		section: 'sites',
		keywords: 'saved cookies sites login signed in'
	},
	{
		name: COPY.routing.defaultLabel,
		section: 'sites',
		keywords: 'default every site tunnel connection route direct'
	},
	{
		name: 'Unlock your saved keys, cookies and tunnels',
		section: 'sites',
		keywords: 'unlock password saved keys cookies tunnels locked restart'
	}
];
