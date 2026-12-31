// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Privacy pane's words, and what somebody can type to find what the registry does not
 * describe. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose who can use Sift, how long you stay signed in, and when Hidden and Sift lock.',
	hidden: {
		/* Always drawn, never folded: Hidden hides, it does not encrypt. */
		help: "Sift doesn't encrypt or move hidden files. It only keeps them off your screen until you enter your PIN.",
		more: "Hidden protects you from someone looking at your screen. It doesn't affect what other users can see."
	},
	siftLock: {
		help: "Lock all of Sift, including Hidden, so nobody can use it while you're away.",
		more: 'Locking Hidden only locks your hidden files.'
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
			help: "Delete your viewing and search history. This doesn't delete your files, ratings, Tags or saved searches.",
			action: 'Clear',
			link: 'Clear your history',
			title: 'Clear your history?',
			consequence:
				'This permanently deletes your record of what you watched, opened and searched for.',
			consequenceMore: "Insights won't include the history you delete.",
			confirm: 'Clear history',
			done: 'Your history is cleared.',
			failed: "Sift couldn't clear your history. Try again."
		}
	},
	/* Ends every sign-in but this browser's, and every invite link not yet used: behind a confirm
	   naming both. */
	everyone: {
		label: 'Sign everyone out',
		help: 'Sign out every other browser and device, and cancel unused invite links. Use this if someone else may have your password.',
		action: 'Sign out',
		title: 'Sign everyone out?',
		consequence:
			'This signs out everyone except this browser, including you on your other devices. It also cancels unused invite links and locks Hidden everywhere.',
		confirm: 'Sign everyone out',
		done: 'Everyone else is signed out',
		failed: "Sift couldn't sign everyone out. Try again."
	},
	/* Who can reach Sift: at the public address from outside, and on the home network. */
	reaching: {
		heading: 'Reaching Sift',
		help: 'Choose which devices can connect to Sift, on your network and outside it.'
	}
} as const;

export const FAILED = {
	name: 'Failed sign-ins',
	help: 'See failed sign-ins from the last 7 days, for every username.',
	count: (tries: number) => (tries === 0 ? 'None' : tries.toLocaleString()),
	outside: (outside: number) => `${outside.toLocaleString()} came from outside your network.`,
	outsideInOneHour: (outside: number, when: string) =>
		`${outside.toLocaleString()} came from outside your network in the hour after ${when}.`,
	which: 'Show which',
	hour: (when: string, tries: number) =>
		`${when}: ${tries.toLocaleString()} ${tries === 1 ? 'failed sign-in' : 'failed sign-ins'}`,
	last: (ago: string) =>
		`See failed sign-ins from the last 7 days, for every username. The last one was ${ago}.`,
	passwordKnown: (tries: number) =>
		`${tries.toLocaleString()} of these had the correct password but the wrong sign-in code. If it wasn't you or a guest, change that password.`,
	unread: "Sift couldn't load failed sign-ins. Reload the page to try again."
};

/* A new key for what Sift keeps sealed, for after somebody else may have read the old one. */
export const KEY = {
	name: 'Key for saved cookies and keys',
	help: 'Create a new key to protect your saved cookies, keys and tunnels. Use this if someone else may have seen the old one.',
	password: 'Your password',
	action: 'Change key',
	done: 'Your saved cookies, keys and tunnels are protected by a new key',
	wrong: "That isn't your password.",
	failed: "Sift couldn't change the key. Try again."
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
