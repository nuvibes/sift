// SPDX-License-Identifier: AGPL-3.0-or-later
/* The General pane's words, and what somebody can type to find the rows it draws itself. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose which deletes you confirm first, and how the Sift app starts, closes and opens links.',
	/* A guest deletes nothing from disk and removes nothing from a file, so confirms neither. */
	guestLede: 'Choose how the Sift app starts, closes and opens links.',
	/* In a browser, the three device rows cannot be answered. */
	inABrowser:
		'Open the Sift app to choose which browser opens links, what the close button does and whether Sift starts with Windows.',
	/* Said when a search or a link lands on a row only the app draws, from a browser. */
	setupInTheApp: 'Open the Sift app to run setup again or restart Sift.',
	sharingInTheApp:
		'Share this library on your network from the Sift app on the computer running Sift.',
	/* The app in client mode: the rows about how this window behaves are this computer's own. */
	thisWindow: {
		heading: (machine: string | null) =>
			machine === null ? 'This window' : `This window, on ${machine}`,
		help: 'Choose which browser opens links, what the close button does and whether Sift starts with Windows, for this device only.'
	},
	startup: 'Starting up',
	startWithWindows: {
		name: 'Start Sift when Windows starts',
		help: 'Start Sift each time you sign in to Windows, so scans, downloads and sharing run without opening it first.'
	},
	confirmations: 'Confirmations',
	askDelete: {
		name: 'Ask before deleting from disk',
		help: "Confirm each delete from disk first, so one wrong press doesn't cost you a file.",
		more: "Ticking Don't ask me again when you delete a file turns this setting off. Turn the setting back on here."
	},
	askRemove: {
		name: 'Ask before removing from a file',
		help: 'Confirm before you remove a person, Site, Collection, Photo Set or tag from a file, wherever you sign in.',
		more: "Ticking Don't ask again before removing when you remove a person or a tag turns this setting off. Turn the setting back on here."
	},
	location: {
		name: 'Library location',
		help: 'Keep the library on this device or connect to another device that has it, without moving or deleting anything.'
	},
	again: {
		label: 'Run setup again',
		help: 'Answer the setup questions again when Sift next opens, such as to connect to a library on another device.',
		more: 'You choose again whether this device keeps the library or connects to another, not where your library is.',
		action: 'Run setup',
		done: 'Sift will ask how to set up the next time it opens'
	},
	restart: {
		label: 'Restart Sift',
		help: 'Close Sift and open it again, which shows the setup questions now if you chose Run setup again.',
		action: 'Restart',
		byHand: 'To see the setup questions now, close Sift and open it again.',
		failed: "Sift couldn't restart itself. Close it and open it again."
	},
	/* The computer running Sift, reached from another computer (the app in client mode, or a
	   browser): what is changed here changes there. */
	server: {
		heading: 'The computer running Sift',
		help: (machine: string | null) =>
			machine === null
				? "Change settings on the computer running Sift, not on the device you're using now."
				: `Change settings on ${machine}, the computer running Sift, not on the device you're using now.`,
		restartHelp:
			'Restart Sift on the computer running it if something is stuck, which keeps everyone using it waiting a few seconds.',
		restarting: (machine: string | null) =>
			`Sift is restarting on ${machine ?? 'the computer running it'}\u2026`,
		cannot: "Sift didn't get the request to restart. Check your connection, then try again.",
		cannotStart:
			"Your change to Start Sift when Windows starts couldn't be saved, so check your connection and try again.",
		slow: "Sift hasn't come back yet. Wait a moment, then reload this page.",
		firewall: {
			label: 'Firewall',
			open: (port: number) => `Windows lets other devices reach Sift on port ${port}.`,
			closed: 'Windows is blocking other devices from reaching Sift.',
			unknown: "Sift couldn't ask Windows whether other devices can reach this library.",
			action: 'Open the firewall port',
			waiting: (machine: string | null) =>
				`Waiting for approval on ${machine ?? 'the computer running Sift'}\u2026`,
			approveThere:
				"Approve this on the computer running Sift, where Windows shows its own prompt. You can't approve the prompt from here.",
			unchanged:
				"Nothing changed. Windows on the computer running Sift didn't get permission to open the port."
		},
		/* The sharing switch of the computer running Sift, from another computer. */
		sharing: {
			help: (address: string | null) =>
				address === null
					? 'Let other devices on your network open Sift.'
					: `Let other devices on your network open Sift at ${address}.`,
			restarting: (machine: string | null) =>
				`Sift is restarting on ${machine ?? 'the computer running it'} to change who can reach it\u2026`,
			offTitle: 'Stop sharing this library?',
			offSays: (machine: string | null) =>
				`Sift restarts on ${machine ?? 'the computer running it'} and stops answering other devices, this window included. Turn sharing back on in the Sift app on ${machine ?? 'the computer running Sift'}.`,
			offConfirm: 'Stop sharing',
			cutOff: (machine: string | null) =>
				`Sift has stopped sharing. To reach Sift from here again, turn sharing back on in the Sift app on ${machine ?? 'the computer running Sift'}.`,
			cannot:
				"Sift didn't get the request to change sharing. Check your connection, then try again."
		}
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		...COPY.startWithWindows,
		key: 'general.start_with_windows',
		section: 'general',
		keywords: 'startup login sign in boot launch automatically autostart windows'
	},
	{
		name: COPY.askDelete.name,
		key: 'editing.delete.ask',
		section: 'general',
		admin: true,
		help: COPY.askDelete.help,
		keywords: 'delete confirm confirmation permanent ask again prompt disk remove'
	},
	{
		name: COPY.askRemove.name,
		key: 'editing.remove.ask',
		section: 'general',
		admin: true,
		help: COPY.askRemove.help,
		keywords: 'chip cross remove take off confirm ask again prompt tag person'
	},
	{
		name: COPY.location.name,
		key: 'general.library_location',
		section: 'general',
		help: COPY.location.help,
		keywords: 'setup set up again first run mode connect another device client server library'
	},
	{
		name: COPY.restart.label,
		key: 'general.restart',
		section: 'general',
		help: COPY.restart.help,
		keywords: 'restart relaunch reopen close open again reload app'
	},
	{
		name: COPY.server.heading,
		key: 'general.server',
		section: 'general',
		admin: true,
		help: COPY.server.help(null),
		keywords: 'server remote other computer client mode restart start with windows host'
	},
	{
		/* No key: the heading is drawn only in the app on another computer, so a result lands on
		   the pane, where the rows it names are drawn wherever this window can answer them. */
		name: COPY.thisWindow.heading(null),
		section: 'general',
		help: COPY.thisWindow.help,
		keywords: 'this device window client mode local app laptop desktop own computer'
	},
	{
		/* Drawn on Privacy and Security, under Reaching Sift, with its words kept here. */
		name: COPY.server.firewall.label,
		section: 'privacy',
		admin: true,
		keywords: 'firewall windows port open block other devices network server remote'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.startup,
		section: 'general',
		keywords: 'start startup windows login boot launch open'
	},
	{
		name: COPY.confirmations,
		key: 'general.confirmations',
		section: 'general',
		admin: true,
		keywords: 'confirm ask before delete remove dialogs'
	},
	{
		name: COPY.again.label,
		key: 'general.run_setup',
		section: 'general',
		keywords: 'setup first run wizard again start over'
	}
];
