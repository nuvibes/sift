// SPDX-License-Identifier: AGPL-3.0-or-later
/* The General pane's words, and what somebody can type to find the rows it draws itself. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Manage your libraries, confirmations, and how the Sift app starts, closes and opens links.',
	/* A guest deletes nothing from disk and removes nothing from a file, so confirms neither. */
	guestLede: 'Choose how the Sift app starts, closes and opens links.',
	/* In a browser, the three device rows cannot be answered. */
	inABrowser:
		'Use the Sift app to choose which browser opens links, what closing the window does and whether Sift starts with Windows.',
	/* Said when a search or a link lands on a row only the app draws, from a browser. */
	setupInTheApp: 'Open the Sift app to run setup again or restart Sift.',
	sharingInTheApp:
		'Share this library on your network from the Sift app on the computer running Sift.',
	/* The app in client mode: the rows about how this window behaves are this computer's own. */
	thisWindow: {
		heading: (machine: string | null) =>
			machine === null ? 'This window' : `This window, on ${machine}`,
		help: 'Choose which browser opens links, what closing the window does and whether Sift starts with Windows. This only applies to this device.'
	},
	startup: 'Starting up',
	startWithWindows: {
		name: 'Start Sift when Windows starts',
		help: 'Automatically start Sift when you sign in to Windows, so it can scan, download and share in the background.'
	},
	confirmations: 'Confirmations',
	askDelete: {
		name: 'Ask before deleting from disk',
		help: 'Confirm before you delete files from disk.',
		more: "Selecting Don't ask me again when you delete a file turns this off."
	},
	askRemove: {
		name: 'Ask before removing from a file',
		help: 'Confirm before you remove a Person, Site, Collection, Photo Set or Tag from a file.',
		more: "Selecting Don't ask again before removing turns this off."
	},
	location: {
		name: 'Library location',
		help: "Choose whether your library is on this device or another one. This doesn't move or delete anything."
	},
	again: {
		label: 'Run setup again',
		help: 'See the setup questions again the next time Sift opens, for example to open a library on another device.',
		more: "This changes whether you use a library on this device or another one. It doesn't move your library.",
		action: 'Run setup',
		done: "You'll see the setup questions the next time Sift opens"
	},
	restart: {
		label: 'Restart Sift',
		help: 'Close Sift and open it again. If you chose Run setup again, this shows the setup questions.',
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
				? "These settings apply to the computer running Sift, not the device you're using now."
				: `These settings apply to ${machine}, the computer running Sift, not the device you're using now.`,
		restartHelp:
			"Restart Sift if it isn't working properly. Everyone using it has to wait a few seconds.",
		restarting: (machine: string | null) =>
			`Sift is restarting on ${machine ?? 'the computer running it'}\u2026`,
		cannot: "Sift didn't receive the request to restart. Check your connection, then try again.",
		cannotStart:
			"Sift couldn't save your change to Start Sift when Windows starts. Check your connection, then try again.",
		slow: 'Sift is still starting. Wait a moment, then reload this page.',
		firewall: {
			label: 'Firewall',
			open: (port: number) => `Windows allows other devices to connect to Sift on port ${port}.`,
			closed: 'Windows is blocking other devices from connecting to Sift.',
			unknown: "Sift couldn't check whether Windows allows other devices to connect.",
			action: 'Open the firewall port',
			waiting: (machine: string | null) =>
				`Waiting for permission on ${machine ?? 'the computer running Sift'}\u2026`,
			approveThere:
				"Click Yes in the Windows prompt on the computer running Sift. You can't do this from here.",
			unchanged: "Windows didn't give permission to open the port, so nothing was changed."
		},
		/* The sharing switch of the computer running Sift, from another computer. */
		sharing: {
			help: (address: string | null) =>
				address === null
					? 'Allow other devices on your network to use Sift.'
					: `Let other devices on your network open Sift at ${address}.`,
			restarting: (machine: string | null) =>
				`Restarting Sift on ${machine ?? 'the computer running it'} to change network sharing\u2026`,
			offTitle: 'Stop sharing this library?',
			offSays: (machine: string | null) =>
				`Sift restarts on ${machine ?? 'the computer running it'} and disconnects every other device, including this one. You can only turn sharing on again in the Sift app on ${machine ?? 'the computer running Sift'}.`,
			offConfirm: 'Stop sharing',
			cutOff: (machine: string | null) =>
				`Network sharing is off. To use Sift from here again, turn it on in the Sift app on ${machine ?? 'the computer running Sift'}.`,
			cannot:
				"Sift didn't receive the request to change sharing. Check your connection, then try again."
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
