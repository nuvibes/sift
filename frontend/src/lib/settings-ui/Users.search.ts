// SPDX-License-Identifier: AGPL-3.0-or-later
/* What somebody can find on the Users pane, declared beside the pane that draws it. */
import type { Searchable } from './search';

/** The list of guests, by the words on its heading and in a search result alike. */
export const GUESTS = {
	name: 'Guests',
	help: 'Create a user for someone else and choose what they can see.'
};

/** The one-press guest, by the words on its row and in a search result alike. */
export const RANDOM_GUEST = {
	name: 'Create a random guest',
	help: 'Let Sift pick a username and password, and write the password down, because it appears only once.'
};

/** What every guest may do, by the words on its heading and in a search result alike. */
export const GUEST_RULES = {
	heading: 'What guests can do',
	help: 'Choose what every guest may do with their own sign-in and with what you share.',
	saved: {
		label: 'Copies saved to a device',
		help: 'See every copy saved to a device in Tasks and Activity, under App History.',
		link: 'Show the copies saved to a device',
		open: 'Open'
	}
} as const;

/** A User's sub-page of what they can see, by the words on its press and in a search result. */
export const GRANTS_PAGE = {
	verb: 'Show what they can see',
	title: (username: string) => `What ${username} can see`,
	help: 'See everything shared with a guest and everything restricted for them, from the menu on their row.',
	loading: 'Loading what they can see',
	admin: 'An admin sees everything in the library, so nothing is shared with them or restricted.',
	shared: 'Shared with them',
	sharedHelp: 'Open a kind to see each thing, and change one with Edit sharing.',
	noneShared: 'Nothing is shared with them yet.',
	restricted: "Can't see",
	restrictedHelp: 'A restrict always wins, whatever else is shared with them.',
	noneRestricted: 'Nothing is restricted for them.',
	everything: 'Everything in the library'
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		...GUESTS,
		key: 'users.guests',
		section: 'users',
		// Nobody looking for this types "guest" first. They type the thing they are trying to do.
		keywords: 'add user invite share people who can sign in new user permissions'
	},
	{
		...RANDOM_GUEST,
		key: 'users.invent',
		section: 'users',
		keywords: 'generate random password create quick invent'
	},
	{
		name: GUEST_RULES.heading,
		key: 'users.guest_rules',
		section: 'users',
		help: GUEST_RULES.help,
		keywords: 'guest guests allow may can rules sign-in password pin save download copy keep'
	},
	{
		name: GUEST_RULES.saved.label,
		key: 'users.saved',
		section: 'users',
		keywords: 'copies saved device downloads record guests'
	},
	{
		name: GRANTS_PAGE.verb,
		key: 'users.grants',
		section: 'users',
		help: GRANTS_PAGE.help,
		keywords:
			'access granted shared restricted permissions what can guest see files folders people tags'
	},
	/* The two headings of a guest's page, found at the menu on their row that opens it. */
	{
		name: GRANTS_PAGE.shared,
		key: 'users.grants',
		section: 'users',
		keywords: 'shared with guest granted access what they can see'
	},
	{
		name: GRANTS_PAGE.restricted,
		key: 'users.grants',
		section: 'users',
		keywords: 'restricted restrict guest blocked denied cannot see'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: 'Your account',
		section: 'users',
		keywords: 'your account admin me'
	}
];
