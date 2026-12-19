// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Swaps pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Set up how you swap with other devices, and read or undo a past swap.',
	/* The swaps that have ended, newest first, each opening its receipt and its Undo. */
	past: {
		heading: 'Past swaps',
		help: 'Open any swap that has ended, newest first, to read its receipt and undo it.',
		none: "You haven't finished a swap yet.",
		all: (count: number) => `Show all ${count.toLocaleString()} swaps`,
		cannotLoad: "Past swaps couldn't be loaded. Reload the page to try again.",
		noun: 'swaps',
		one: 'swap',
		open: 'Receipt',
		close: 'Hide receipt',
		undone: 'Undone',
		sent: 'Sent',
		received: 'Received',
		both: 'Sent and received'
	},
	/* The tunnel a join goes through. Which tunnels can host one is said on Sites and Tunnels. */
	tunnels: {
		heading: 'Tunnels',
		help: 'Choose the tunnel your side of a swap goes through when you join one.',
		more: 'A swap always goes through one of your tunnels, never your own connection.',
		hosting:
			'To host one, the tunnel must be made on a P2P VPN server with port forwarding on. Each tunnel says whether it can, in',
		link: 'Sites and Tunnels',
		join: {
			name: 'Tunnel for joining a swap',
			chosen: (tunnel: string) => `Joins through ${tunnel}.`,
			unchosen: 'Not chosen yet. You choose it on the swap screen when you join a swap.',
			gone: 'The tunnel it used has been deleted. Choose another on the swap screen.',
			unread: "Your tunnels couldn't be read. The swap screen shows the one you chose.",
			open: 'Open',
			openLabel: 'Open the swap screen'
		}
	},
	/* The id a swap tells another Sift about this install, and its reset. */
	deviceId: {
		heading: 'Your device',
		help: 'See the id another Sift is shown when you swap files with it through one of your tunnels.',
		label: 'Your device id',
		locked: "Your saved keys are locked, so there's no device id to show yet.",
		notYet: 'Sift creates it the first time you start or join a swap.',
		copy: 'Copy',
		copied: 'Device id copied',
		more: 'More for your device id',
		reset: {
			press: 'Reset device id',
			title: 'Reset device id?',
			consequence: 'Swaps you start after this show a new id.'
		},
		wasReset: 'Device id reset',
		cannotLoad: "Your device id couldn't be loaded. Reload the page to try again.",
		cannotReset: "The device id couldn't be reset."
	},
	/* The devices a swap has met, by the name given them here; never anything they say. */
	partners: {
		heading: "Devices you've swapped with",
		help: 'Name, forget or swap again with each device you both said the code matches for.',
		helpMore:
			'A name helps you know a device next time. Swap again starts a swap only that device can join, the way your last one with it went. It still needs a new token and the code compared.',
		none: "You haven't swapped with another device yet.",
		more: 'More for this device',
		again: 'Swap again',
		rename: 'Rename',
		name: 'Name',
		save: 'Save',
		cancel: 'Cancel',
		forget: {
			press: 'Forget',
			title: 'Forget this device?',
			consequence:
				"Its name goes, and it's off the Swap again list. What its swaps did stays in History."
		},
		renamed: 'Device renamed',
		forgotten: 'Device forgotten',
		cannotLoad: "The devices couldn't be loaded. Reload the page to try again.",
		cannotSave: "That couldn't be saved. Try again in a moment."
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.past.heading,
		key: 'swaps.past',
		section: 'swaps',
		help: COPY.past.help,
		keywords: 'swap swaps exchange past history receipt undo ended finished another sift'
	},
	{
		name: COPY.deviceId.label,
		key: 'swaps.device_id',
		section: 'swaps',
		help: 'See the id a swap shows another Sift, and reset it.',
		keywords: 'swap device id reset another sift token code share exchange recognized'
	},
	{
		name: COPY.deviceId.heading,
		key: 'swaps.device',
		section: 'swaps',
		help: COPY.deviceId.help,
		keywords: 'swap swaps another sift device id exchange'
	},
	{
		name: COPY.partners.heading,
		key: 'swaps.partners',
		section: 'swaps',
		help: 'Name or forget the devices you have swapped with.',
		keywords: 'swap swaps device devices partner name rename forget another sift'
	},
	{
		name: COPY.tunnels.heading,
		key: 'swaps.tunnels',
		section: 'swaps',
		help: COPY.tunnels.help,
		keywords: 'swap tunnel tunnels host join vpn route port forwarding p2p exchange another sift'
	},
	{
		name: COPY.tunnels.join.name,
		key: 'swaps.join_tunnel',
		section: 'swaps',
		help: COPY.tunnels.help,
		keywords: 'swap join guest tunnel dial connect through vpn'
	}
];
