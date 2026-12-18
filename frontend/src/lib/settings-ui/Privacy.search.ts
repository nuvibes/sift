// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Privacy pane's words, and what somebody can type to find what the registry does not
 * describe. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'How long you stay signed in, what Hidden hides, and when Sift locks.',
	hidden: {
		/* Always drawn, never folded: Hidden hides, it does not encrypt. */
		help: "Hidden files aren't encrypted or moved, only kept out of your lists, counts and search until you enter your PIN.",
		more: 'Hidden guards against someone looking at your screen, not against other users.'
	},
	siftLock: {
		help: 'Lock the whole app, in every tab, until you unlock it, which locks Hidden too.',
		more: 'Locking Hidden only hides your hidden files.'
	},
	/** The block holding "Hide your profile folder in paths": how a file's full location reads. */
	locations: {
		heading: 'File locations'
	},
	searchHistory: {
		heading: 'Search history'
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
				"Sift deletes its record of what you've watched, the pages you've opened and what you've searched for. Insights counts again from what is left. This can't be undone.",
			confirm: 'Clear history',
			done: 'Your history is cleared.',
			failed: "Your history couldn't be cleared. Try again."
		}
	},
	/* Ends every sign-in but this browser's, and every invite link not yet used: behind a confirm
	   naming both. */
	everyone: {
		label: 'Sign everyone out',
		help: "Sign out every browser and device but this one, and stop invite links that haven't been used.",
		action: 'Sign out',
		title: 'Sign everyone out?',
		consequence:
			"Everyone but this browser is signed out, including you on your other devices, and invite links that haven't been used stop working. Hidden locks everywhere it's open.",
		confirm: 'Sign everyone out',
		done: 'Everyone else is signed out',
		failed: "Sift couldn't sign everyone out. Try again."
	},
	/* A pointer, not a list: what left this device is Activity's History filtered to saves,
	   which keeps every save and says who saved what. */
	saved: {
		label: 'Copies saved to a device',
		help: 'See every copy saved to a device in Tasks and Activity, under App History.',
		link: 'Show the copies saved to a device',
		open: 'Open'
	}
} as const;

export const FAILED = {
	name: 'Failed sign-ins',
	help: 'See the sign-ins refused in the last 7 days, for any username.',
	count: (tries: number, outside: number) =>
		tries === 0
			? 'None'
			: outside === 0
				? `${tries}`
				: `${tries}, ${outside} from outside your network`,
	last: (ago: string) =>
		`See the sign-ins refused in the last 7 days, for any username, the last of them ${ago}.`,
	passwordKnown: (tries: number) =>
		`${tries} of these had the right password but not the code. If that wasn't you or a guest, change the password.`,
	unread: "Failed sign-ins couldn't be loaded. Reload the page to try again."
};

export const SEARCHABLE: Searchable[] = [
	{
		name: FAILED.name,
		help: FAILED.help,
		section: 'privacy',
		keywords: 'failed sign in login attempts wrong password refused attack brute force'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: 'Sign-in',
		section: 'privacy',
		keywords: 'sign in session how long stay signed in login'
	},
	{
		name: COPY.everyone.label,
		key: 'privacy.sign_out_everyone',
		section: 'privacy',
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
		name: 'Save to device',
		section: 'privacy',
		keywords: 'save to device download copy phone strip location'
	},
	{
		name: COPY.saved.label,
		key: 'privacy.saved',
		section: 'privacy',
		keywords: 'copies saved device downloads record'
	},
	{
		name: COPY.locations.heading,
		section: 'privacy',
		keywords: 'file locations paths profile folder hide'
	},
	{
		name: COPY.searchHistory.heading,
		key: 'privacy.search_history',
		section: 'privacy',
		keywords: 'search history recent searches forget clear keep'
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
