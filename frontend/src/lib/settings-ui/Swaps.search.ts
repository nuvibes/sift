// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Swaps pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Set up how you swap files with other people.',
	/* What left this pane for the Swaps page, each a press away. */
	page: {
		heading: 'On the Swaps page',
		help: 'Start or join a Swap, answer requests or review previous Swaps.',
		open: 'Open',
		partners: "Open the devices you've swapped with on the Swaps page",
		past: 'Open past Swaps on the Swaps page'
	},
	/* The swaps that have ended, newest first, each opening its receipt and its Undo. */
	past: {
		heading: 'Past Swaps',
		help: 'Review previous Swaps.',
		none: 'No previous Swaps yet.',
		cannotLoad: "Sift couldn't load past Swaps. Reload the page to try again.",
		noun: 'Swaps',
		open: 'Show receipt',
		close: 'Hide receipt',
		undone: 'Undone',
		sent: 'Sent',
		received: 'Received',
		both: 'Sent and received'
	},
	/* The tunnel a join goes through. Which tunnels can host one is said on Sites and Tunnels. */
	tunnels: {
		heading: 'Tunnels',
		help: 'Set the default tunnel used for a Swap.',
		about: 'the tunnels for a Swap',
		more: "Swaps always use a tunnel, so the other person can't see your IP address.",
		hosting:
			'To start a Swap, you need a tunnel to a P2P VPN server with port forwarding turned on. See which of your tunnels can start a Swap in',
		link: 'Sites and Tunnels',
		usual: {
			name: 'Default tunnel',
			placeholder: 'Choose a tunnel',
			gone: 'The default tunnel was deleted. Select another one.',
			unread: "Sift couldn't load your tunnels. Reload the page to try again.",
			cannotHost: (tunnel: string) =>
				`${tunnel} can't start a Swap. When you start a Swap or approve a request, select another tunnel on the Swaps page.`,
			cannotSave: "Sift couldn't save the default tunnel. Try again."
		}
	},
	/* The id a swap tells another Sift about this install, and its reset. */
	deviceId: {
		heading: 'Your device',
		help: 'See the ID the other person is shown when you swap, and reset it.',
		label: 'Your device ID',
		locked: "Your saved keys are locked, so Sift can't show your device ID.",
		notYet: 'Sift creates your device ID the first time you start or join a Swap.',
		copy: 'Copy',
		copied: 'Device ID copied',
		more: 'More for your device ID',
		reset: {
			press: 'Reset device ID',
			title: 'Reset device ID?',
			consequence:
				"You'll get a new ID. People you've swapped with will see you as a new device, and they can't use Swap again with your old ID."
		},
		wasReset: 'Device ID reset',
		cannotLoad: "Sift couldn't load your device ID. Reload the page to try again.",
		cannotReset: "Sift couldn't reset the device ID."
	},
	/* The devices a swap has met, by the name given them here; never anything they say. */
	partners: {
		heading: "Devices you've swapped with",
		help: "Previous devices you've swapped with.",
		helpAbout: "devices you've swapped with",
		helpMore:
			"Assign a device a memorable name for your next Swap with it. Swapping with it again starts a Swap that only that device can join. You'll still need to send a new token to the recipient.",
		none: 'No previous devices yet.',
		more: (device: string) => `More for ${device}`,
		noun: 'devices',
		again: 'Swap again',
		rename: 'Rename',
		name: 'Name',
		save: 'Save',
		cancel: 'Cancel',
		forget: {
			press: 'Forget',
			title: (device: string) => `Forget ${device}?`,
			consequence:
				'This removes the device from this list and deletes the name you gave it. Your previous Swaps stay in History.'
		},
		renamed: 'Device renamed',
		forgotten: 'Device forgotten',
		cannotLoad: "Sift couldn't load the devices. Reload the page to try again.",
		cannotSave: "Sift couldn't save your change. Try again in a moment."
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.page.heading,
		key: 'swaps.page',
		section: 'swaps',
		help: COPY.page.help,
		keywords: 'swap swaps page start join exchange request requests approve decline'
	},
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
		help: 'See the ID the other person sees when you swap, or reset it.',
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
		help: "Previous devices you've swapped with.",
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
		name: COPY.tunnels.usual.name,
		key: 'swaps.default_tunnel',
		section: 'swaps',
		help: COPY.tunnels.help,
		keywords: 'swap default tunnel start join approve request guest dial connect through vpn'
	}
];
