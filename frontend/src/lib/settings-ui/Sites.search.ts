// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Sites and Tunnels pane: cookies, the tunnels, and which Site uses which: its words, and
 * what somebody can type to find them. */
import { counted } from '$lib/entity/entity-counts';
import type { Searchable } from './search';

export const COPY = {
	lede: 'Store cookies for Sites that need them for downloads, or set up a tunnel.',
	cookies: {
		name: 'Cookies',
		help: "Add your browser's cookies so Sift can download from Sites that need them.",
		lede: 'Add cookies so Sift can download from Sites that need them. Sift encrypts the cookies with your password.',
		row: 'Saved cookies',
		none: 'No cookies saved yet.',
		savedFor: (site: string) => `You have cookies saved for ${site}.`,
		saved: (n: number) => `You have cookies saved for ${counted(n)} Sites.`,
		edit: 'Edit cookies'
	},
	unlock: {
		name: 'Unlock your saved keys',
		help: 'Enter your password to unlock your saved cookies, tunnels and keys.'
	},
	tunnels: {
		name: 'Tunnels',
		help: 'Set up a tunnel to hide your IP address from a Site you download from.',
		lede: 'Set up a tunnel to hide your IP address from a Site you download from, to use with a Swap, or to download from Sites that are restricted or require age verification. Sift supports WireGuard configuration files for tunnels.',
		noFallback:
			"A Site set to use a tunnel that isn't connected doesn't download at all. When a Site is set to download using a tunnel, Sift never falls back to using your own IP address.",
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
			can: 'Can start a Swap',
			cannot:
				"This tunnel can't start a Swap. You need a tunnel to a P2P VPN server with port forwarding turned on.",
			untried: 'Not tried for a Swap yet'
		},
		/* "P2P VPN server", not "P2P server": a VPN or proxy server keeps its word, and a bare
		   "server" is the retired word for this device. */
		hostingHelp:
			'To start a Swap, you need a tunnel to a P2P VPN server with port forwarding turned on. Downloads through that tunnel pause for a moment when a Swap starts or ends.',
		/* The press that asks, through the tunnel, which address a Site sees. The screen draws the
		   address after `seen`, and `seenPhrase` names it for the control that uncovers it. */
		check: {
			press: 'Check',
			pressFor: (name: string) => `Check the tunnel ${name}`,
			asking: 'Checking the tunnel. This can take a few seconds.',
			seen: (name: string) => `When Sift downloads through ${name}, a Site sees this IP address:`,
			seenPhrase: (name: string) => `the IP address a Site sees through ${name}`,
			noAnswer:
				"Sift couldn't tell which IP address a Site sees through this tunnel. The tunnel may still be working, so try again in a few minutes.",
			off: "The tunnel isn't connected. Connect the tunnel to check it."
		},
		imported: 'Tunnel imported. Turn the tunnel on to use it.',
		use: (name: string) => `Use ${name}`,
		replaceFor: (name: string) => `Replace the configuration for ${name}`,
		replaced: (name: string) => `Configuration replaced for ${name}.`,
		emptyFile: 'That file is empty. Choose the configuration file from your VPN provider.',
		replace: 'Replace',
		deleteNamed: (name: string) => `Delete the tunnel ${name}`,
		import: 'Import a tunnel',
		drop: 'Drop a WireGuard file here',
		chooseLabel: 'Choose a WireGuard file',
		choose: 'Choose a file',
		fileFrom: 'A',
		fileRest:
			"file from your VPN provider. Sift doesn't upload anything until you click Import tunnel.",
		nameLabel: 'Name',
		nameHelp: 'Enter a name for this tunnel.',
		configLabel: 'Configuration',
		configHelp: 'Choose a file above or paste the configuration.',
		lockedFirst:
			'Enter your password at the top of this page to unlock your saved cookies and tunnels. You need to do this each time Sift restarts.',
		importButton: 'Import tunnel',
		deleteTitle: (name: string | null) =>
			name ? `Delete the tunnel ${name}?` : 'Delete this tunnel?',
		/* NOT "Sites sent through it use your own connection": the route is left pointing at the
		   deleted tunnel on purpose (`delete_tunnel`, and the routes table's own note), so those
		   Sites refuse to download until they are pointed somewhere else. */
		deleteSays:
			"This deletes the tunnel's configuration. Sites that use it stop downloading until you select another tunnel or your own IP address for them.",
		deleteConfirm: 'Delete'
	},
	routing: {
		name: 'Site tunnels',
		help: 'Choose which connection each Site uses for downloads.',
		nothingYet: 'Every Site uses your own IP address until you import a tunnel above.',
		ownIp: 'Every Site uses your own IP address unless you select a tunnel for it.',
		direct: 'Direct (your own IP address)',
		useDefault: 'Default',
		deleted: 'Deleted tunnel',
		defaultLabel: 'Default for every Site',
		defaultHelp: "Choose the default connection for Sites you haven't set yourself.",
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
