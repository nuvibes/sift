// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Privacy pane's words, and what somebody can type to find what the registry does not
 * describe. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose how long you stay signed in, what Hidden hides, and when Sift locks.',
	hidden: {
		/* Always drawn, never folded: Hidden hides, it does not encrypt. */
		help: "Hidden files aren't encrypted or moved, only kept out of your lists, counts and search until you enter your PIN.",
		more: 'Hidden guards against someone looking at your screen, not against other users.'
	},
	siftLock: {
		help: "Lock all of Sift, Hidden included, so nobody can use Sift while you're away.",
		more: 'Locking Hidden only hides your hidden files.'
	},
	/** The block holding "Hide your profile folder in paths": how a file's full location reads. */
	locations: {
		heading: 'File locations'
	},
	/* Your own history of use: the switch that pauses it is the registry's row; clearing it is a
	   press, behind a confirm naming what goes and what stays. */
	yourHistory: {
		heading: 'Your history',
		clear: {
			label: 'Clear your history',
			help: "Delete Sift's record of what you watched, opened and searched for, keeping your files, ratings, tags and saved searches.",
			action: 'Clear',
			link: 'Clear your history',
			title: 'Clear your history?',
			consequence:
				"Sift deletes its record of what you've watched, the pages you've opened and what you've searched for, and this can't be undone.",
			consequenceMore: 'Insights is counted again without the deleted history.',
			confirm: 'Clear history',
			done: 'Your history is cleared.',
			failed: "Your history couldn't be cleared. Try again."
		}
	},
	/* Ends every sign-in but this browser's, and every invite link not yet used: behind a confirm
	   naming both. */
	everyone: {
		label: 'Sign everyone out',
		help: 'Sign out every other browser and device, and stop unused invite links, when another person may have your password.',
		action: 'Sign out',
		title: 'Sign everyone out?',
		consequence:
			"Everyone but this browser is signed out, including you on your other devices, and invite links that haven't been used stop working. Hidden locks everywhere it's open.",
		confirm: 'Sign everyone out',
		done: 'Everyone else is signed out',
		failed: "Sift couldn't sign everyone out. Try again."
	},
	/* Who can reach Sift: at the public address from outside, and on the home network. */
	reaching: {
		heading: 'Reaching Sift',
		help: 'Choose who can reach Sift: devices on your home network, and anyone outside it at your public address.'
	}
} as const;

export const FAILED = {
	name: 'Failed sign-ins',
	help: 'See the sign-ins refused in the last 7 days, for any username.',
	count: (tries: number) => (tries === 0 ? 'None' : tries.toLocaleString()),
	outside: (outside: number) => `${outside.toLocaleString()} came from outside your network.`,
	outsideInOneHour: (outside: number, when: string) =>
		`${outside.toLocaleString()} came from outside your network in the hour starting ${when}.`,
	which: 'Show which',
	hour: (when: string, tries: number) =>
		`${when}: ${tries.toLocaleString()} ${tries === 1 ? 'failed sign-in' : 'failed sign-ins'}`,
	last: (ago: string) =>
		`See the sign-ins refused in the last 7 days, for any username, the last of them ${ago}.`,
	passwordKnown: (tries: number) =>
		`${tries.toLocaleString()} of these sign-ins had the right password but not the right code. If neither you nor a guest tried, change that password.`,
	unread: "Failed sign-ins couldn't be loaded. Reload the page to try again."
};

/* A new key for what Sift keeps sealed, for after somebody else may have read the old one. */
export const KEY = {
	name: 'Key for saved cookies and keys',
	help: 'Protect your saved cookies, keys and tunnels with a new key when another person may have read the old one.',
	password: 'Your password',
	action: 'Change key',
	done: 'Your saved cookies, keys and tunnels are protected by a new key',
	wrong: "That isn't your password.",
	failed: "The key couldn't be changed. Try again."
};

export const SEARCHABLE: Searchable[] = [
	{
		name: KEY.name,
		key: 'privacy.saved_key',
		section: 'privacy',
		admin: true,
		help: KEY.help,
		keywords: 'master key rotate rekey re-encrypt secrets cookies tunnels leak break-in stolen'
	},
	{
		name: FAILED.name,
		help: FAILED.help,
		section: 'privacy',
		admin: true,
		keywords: 'failed sign in login attempts wrong password refused attack brute force'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: 'Sign-in',
		section: 'privacy',
		admin: true,
		keywords: 'sign in session how long stay signed in login'
	},
	{
		name: COPY.everyone.label,
		key: 'privacy.sign_out_everyone',
		section: 'privacy',
		admin: true,
		help: COPY.everyone.help,
		keywords: 'sign everyone out log out all sessions devices invites stolen revoke'
	},
	{
		name: 'Hidden',
		section: 'privacy',
		keywords: 'hidden vault private hide pin'
	},
	{
		name: 'Auto-lock',
		section: 'privacy',
		keywords: 'auto lock lock hidden idle away timeout'
	},
	{
		name: 'Sift lock',
		section: 'privacy',
		keywords: 'lock sift pin password shut'
	},
	{
		name: COPY.reaching.heading,
		key: 'privacy.reaching',
		section: 'privacy',
		admin: true,
		help: COPY.reaching.help,
		keywords:
			'reach outside internet public address network sharing lan firewall exposed tunnel proxy'
	},
	{
		name: COPY.locations.heading,
		section: 'privacy',
		admin: true,
		keywords: 'file locations paths profile folder hide'
	},
	{
		name: COPY.yourHistory.heading,
		key: 'privacy.your_history',
		section: 'privacy',
		help: COPY.yourHistory.clear.help,
		keywords: 'history watched viewed pages visits pause stop recording insights'
	},
	{
		name: COPY.yourHistory.clear.label,
		key: 'privacy.clear_history',
		section: 'privacy',
		help: COPY.yourHistory.clear.help,
		keywords: 'clear delete erase forget history watched pages searches insights'
	}
];
