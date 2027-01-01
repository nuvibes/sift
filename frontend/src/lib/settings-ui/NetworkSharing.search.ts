// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const NETWORK_SHARING = {
	heading: 'Network sharing',
	lede: 'Use Sift from other devices on your network.',
	name: 'Share this library on your network',
	help: 'Allow other devices on your network to use Sift.',
	rowHelp:
		'Anyone on your network can open the sign-in page, but they still need a username and password.',
	rowMore:
		"Sift doesn't encrypt connections on your network. For an encrypted connection, use a VPN to connect to your home network.",
	prompts:
		'Turning this on restarts Sift, which takes a few seconds. You also need to allow other devices in Windows Firewall.',
	promptsMore:
		'Sift can open the firewall port for you, and Windows asks for your permission. Sift only opens the port it uses, and only on private networks.'
};

export const SEARCHABLE: Searchable[] = [
	{
		...NETWORK_SHARING,
		key: 'privacy.network_sharing',
		section: 'privacy',
		keywords:
			'lan network address phone tablet remote access other computer device ip port firewall windows'
	},
	{
		name: NETWORK_SHARING.heading,
		section: 'privacy',
		keywords: 'network sharing lan phone other devices address share library'
	}
];
