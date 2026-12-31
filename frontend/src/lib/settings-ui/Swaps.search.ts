// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Swaps pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Set up how you swap with other devices.',
	/* What left this pane for the Swaps page, each a press away. */
	page: {
		heading: 'On the Swaps page',
		help: 'Open the Swaps page to start or join a swap, answer requests and undo a past swap.',
		open: 'Open',
		partners: "Open the devices you've swapped with on the Swaps page",
		past: 'Open past swaps on the Swaps page'
	},
	/* The swaps that have ended, newest first, each opening its receipt and its Undo. */
	past: {
		heading: 'Past swaps',
		help: 'Open any swap that has ended, newest first, to read its receipt and undo it.',
		none: "You haven't finished a swap yet.",
		cannotLoad: "Past swaps couldn't be loaded. Reload the page to try again.",
		noun: 'swaps',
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
		about: 'the tunnels a swap goes through',
		more: 'A swap always goes through one of your tunnels, so the other person never sees your own IP address.',
		hosting:
			'To start a swap, you need a tunnel created on a P2P VPN server with port forwarding on. See which of your tunnels can start a swap in',
		link: 'Sites and Tunnels',
		usual: {
			name: 'Default tunnel',
			placeholder: 'Choose a tunnel',
			gone: 'The default tunnel has been deleted. Choose another tunnel.',
			unread: "Your tunnels couldn't be loaded. Reload the page to try again.",
			cannotHost: (tunnel: string) =>
				`${tunnel} can't start a swap. When you start a swap or approve a request, choose another tunnel on the Swaps screen.`,
			cannotSave: "The default tunnel couldn't be saved. Try again."
		}
	},
	/* The id a swap tells another Sift about this install, and its reset. */
	deviceId: {
		heading: 'Your device',
		help: 'See the id the other person is shown when you swap, and reset it.',
		label: 'Your device id',
		locked: "Your saved keys are locked, so there's no device id to show yet.",
		notYet: 'Sift creates your device id the first time you start or join a swap.',
		copy: 'Copy',
		copied: 'Device id copied',
		more: 'More for your device id',
		reset: {
			press: 'Reset device id',
			title: 'Reset device id?',
			consequence:
				"After the reset, swaps show a new id. People you've swapped with see you as a new device, and their Swap again with your old id stops working."
		},
		wasReset: 'Device id reset',
		cannotLoad: "Your device id couldn't be loaded. Reload the page to try again.",
		cannotReset: "The device id couldn't be reset."
	},
	/* The devices a swap has met, by the name given them here; never anything they say. */
	partners: {
		heading: "Devices you've swapped with",
		help: "Name a device you've swapped with, forget the device, or swap with it again.",
		helpAbout: "devices you've swapped with",
		helpMore:
			'Name a device to recognize it next time. Swap again starts a swap that only that device can join, set up like your last swap with it. You still send a new token and compare the code.',
		none: "You haven't swapped with another device yet.",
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
				'The device leaves your Swap again list, and the name you gave the device is deleted. Your past swaps stay in History.'
		},
		renamed: 'Device renamed',
		forgotten: 'Device forgotten',
		cannotLoad: "The devices couldn't be loaded. Reload the page to try again.",
		cannotSave: "Your change couldn't be saved. Try again in a moment."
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
		help: 'See the id the other person is shown when you swap, and reset it.',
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
		help: "Name or forget the devices you've swapped with.",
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
