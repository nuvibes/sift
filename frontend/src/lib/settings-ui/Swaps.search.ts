// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Swaps pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	/* The swaps that have ended, newest first, each opening its receipt and its Undo. */
	past: {
		heading: 'Past swaps',
		help: 'Every swap that has ended, newest first. Open one to read its receipt, and to undo it.',
		none: "You haven't finished a swap yet.",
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
	/* Where the tunnels a swap goes through are chosen: they stay with Sites. */
	tunnels: {
		heading: 'Tunnels',
		help: 'A swap goes through one of your tunnels. Which tunnels can host a swap, and the one a join goes through, are under Sites and Tunnels.',
		link: 'Open Sites and Tunnels'
	},
	/* The id a swap tells another Sift about this install, and its reset. */
	deviceId: {
		heading: 'Your device',
		help: 'A swap sends files to another Sift, and brings theirs here, through one of your tunnels. The other Sift is shown this id.',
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
		help: 'A device is kept once you both said the code matches. A name helps you know it next time. Swap again starts a swap only that device can join, the way your last one with it went. It still needs a new token and the code compared.',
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
		help: 'The id a swap shows another Sift, and resetting it.',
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
		help: 'The devices you have swapped with, named and forgotten here.',
		keywords: 'swap swaps device devices partner name rename forget another sift'
	},
	{
		name: COPY.tunnels.heading,
		key: 'swaps.tunnels',
		section: 'swaps',
		help: COPY.tunnels.help,
		keywords: 'swap tunnel tunnels host join vpn route'
	}
];
