// SPDX-License-Identifier: AGPL-3.0-or-later
/* Sharing the library on the local network, drawn on Privacy and Security under Reaching Sift. Not
 * a plain setting: the address it hands out is worked out at the moment it is switched on. */
import type { Searchable } from './search';

/** The switch, by the words on the pane and in a search result alike. */
export const NETWORK_SHARING = {
	heading: 'Network sharing',
	lede: 'Open Sift from other devices on your home network, not only on the computer running Sift.',
	name: 'Share this library on your network',
	help: 'Let other devices on your network open Sift.',
	rowHelp:
		'Let anyone on your network reach the sign-in screen, where they still need a username and password.',
	rowMore:
		"Connections on your home network aren't encrypted. For an encrypted connection, reach the computer running Sift through a VPN into your home network.",
	/* What a person sees when it goes on, said before they press it. */
	prompts:
		'Turning on sharing restarts Sift, which takes a few seconds. Windows then keeps other devices out until you allow them.',
	promptsMore:
		'Sift offers to ask Windows for you, and Windows shows its own prompt asking for your permission. Sift opens only its own port, and only on private networks.'
};

export const SEARCHABLE: Searchable[] = [
	{
		...NETWORK_SHARING,
		key: 'privacy.network_sharing',
		section: 'privacy',
		keywords:
			'lan network address phone tablet remote access other computer device ip port firewall windows'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: NETWORK_SHARING.heading,
		section: 'privacy',
		keywords: 'network sharing lan phone other devices address share library'
	}
];
