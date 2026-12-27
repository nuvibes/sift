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
	help: "Let Sift choose a new guest's username and password, then copy the password, because Sift shows it only once."
};

/** The groups of guests, by the words on the pane and in a search result alike. */
export const GROUPS = {
	name: 'Groups of guests',
	help: 'Add guests to a group, then share a file, folder, person or tag with every guest in it.',
	field: 'Group name',
	create: 'Create group',
	none: 'No groups yet.',
	notLoaded: "The groups couldn't be loaded. Reload the page to try again.",
	nameTaken: 'A group already has that name.',
	nameNeeded: 'Type a name for the group.',
	notCreated: "That group couldn't be created.",
	notRenamed: "That name couldn't be saved.",
	given: (things: number): string =>
		things === 0
			? 'Nothing is shared with this group yet'
			: things === 1
				? '1 thing shared or restricted'
				: `${things} things shared or restricted`,
	/** After the one thing a group was given, by name. */
	shared: 'Shared',
	restricted: 'Restricted',
	things: 'Shared or restricted',
	losing: 'What each guest loses',
	lostBy: (guest: string): string => `Lost by ${guest}`,
	showWhich: 'Show which',
	thingsNotLoaded: "This list couldn't be loaded. Reload the page to try again.",
	inIt: 'In this group',
	empty: 'No guests are in this group yet.',
	add: 'Add a guest',
	addOne: 'Add',
	/** The same act from a guest's own row, where the groups are what is chosen. */
	addTo: 'Add to group',
	takeOut: 'Remove',
	noGuests: 'There are no guests yet.',
	everyone: 'Every guest is in this group.',
	rename: 'Rename',
	remove: 'Delete group',
	removeName: 'Delete this group',
	removeHelp: 'Delete this group and stop sharing what you shared with the group.',
	removed: (name: string): string => `Deleted the group ${name}`
} as const;

/** What every guest may do, by the words on its heading and in a search result alike. */
export const GUEST_RULES = {
	heading: 'What guests can do',
	help: 'Choose what every guest may do with their own sign-in and with what you share.',
	saved: {
		label: 'Copies saved to a device',
		help: 'See every copy anyone saved to a device, in Settings > Tasks and Activity > App History.',
		link: 'Show the copies saved to a device',
		open: 'Open'
	}
} as const;

/** A User's sub-page of what they can see, by the words on its press and in a search result. */
export const GRANTS_PAGE = {
	verb: 'Show what this guest can see',
	title: (username: string) => `What ${username} can see`,
	help: 'See everything shared with a guest and everything restricted for them, from the menu on their row.',
	loading: 'Loading what this guest can see',
	admin: 'An admin sees everything in the library, so nothing is shared with them or restricted.',
	shared: 'Shared with this guest',
	sharedHelp: 'Open a kind to see each thing, and change one with Edit sharing.',
	noneShared: 'Nothing is shared with this guest yet.',
	restricted: "Can't see",
	restrictedHelp: 'Restricted always wins, whatever else you share with this guest.',
	noneRestricted: 'Nothing is restricted for this guest.',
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
		name: GROUPS.name,
		key: 'users.groups',
		section: 'users',
		help: GROUPS.help,
		keywords: 'group groups guests share with several many everyone team family friends members'
	},
	/* The names a group's row draws, found at the groups. */
	{ name: GROUPS.field, key: 'users.groups', section: 'users', keywords: 'group name rename' },
	{
		name: GROUPS.things,
		key: 'users.groups',
		section: 'users',
		keywords: 'group given shared restricted things'
	},
	{ name: GROUPS.inIt, key: 'users.groups', section: 'users', keywords: 'group members guests' },
	{ name: GROUPS.add, key: 'users.groups', section: 'users', keywords: 'group add guest member' },
	{
		name: GROUPS.removeName,
		key: 'users.groups',
		section: 'users',
		keywords: 'group delete remove'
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
