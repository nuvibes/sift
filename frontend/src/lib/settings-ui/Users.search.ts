// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const GUESTS = {
	name: 'Guests',
	help: 'Add guests, and choose what they can see and do.'
};

export const RANDOM_GUEST = {
	name: 'Create a random guest',
	help: 'Create a guest with a random username and password. Sift only shows the password once.'
};

export const GROUPS = {
	name: 'Groups of guests',
	help: 'Share files, folders, People or Tags with several guests at the same time.',
	field: 'Group name',
	create: 'Create group',
	none: 'No groups yet.',
	notLoaded: "Sift couldn't load the groups. Reload the page to try again.",
	nameTaken: 'You already have a group with that name.',
	nameNeeded: 'Type a name for the group.',
	notCreated: "Sift couldn't create that group.",
	notRenamed: "Sift couldn't save that name.",
	given: (things: number): string =>
		things === 0
			? "You haven't shared anything with this group yet"
			: things === 1
				? '1 thing shared or restricted'
				: `${things} things shared or restricted`,
	shared: 'Shared',
	restricted: 'Restricted',
	things: 'Shared or restricted',
	losing: 'What each guest loses',
	lostBy: (guest: string): string => `Lost by ${guest}`,
	showWhich: 'Show which',
	thingsNotLoaded: "Sift couldn't load this list. Reload the page to try again.",
	inIt: 'In this group',
	empty: 'No guests are in this group yet.',
	add: 'Add a guest',
	addOne: 'Add',
	addTo: 'Add to group',
	takeOut: 'Remove',
	noGuests: 'No guests yet.',
	everyone: 'Every guest is in this group.',
	rename: 'Rename',
	remove: 'Delete group',
	removeName: 'Delete this group',
	removeHelp:
		'Delete this group. Its guests lose access to anything you only shared with the group.',
	removed: (name: string): string => `Deleted the group ${name}`
} as const;

export const GUEST_RULES = {
	heading: 'What guests can do',
	help: 'Choose what guests can do with their account and the files you share.',
	saved: {
		label: 'Copies saved to a device',
		help: 'See every file someone saved to their own device, in Settings > Tasks and Activity > App History.',
		link: 'Show the copies saved to a device',
		open: 'Open'
	}
} as const;

export const GRANTS_PAGE = {
	verb: 'Show what this guest can see',
	title: (username: string) => `What ${username} can see`,
	help: "See everything you shared with a guest and everything you restricted. You can also open this from the guest's menu.",
	loading: 'Loading what this guest can see',
	admin: 'Admins can see everything in the library.',
	shared: 'Shared with this guest',
	sharedHelp: 'Click a type to see each item, and use Edit sharing to change it.',
	noneShared: "You haven't shared anything with this guest yet.",
	restricted: "Can't see",
	restrictedHelp: 'Restricted always overrides Shared.',
	noneRestricted: "You haven't restricted anything for this guest.",
	everything: 'Everything in the library'
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		...GUESTS,
		key: 'users.guests',
		section: 'users',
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
	{
		name: 'Your account',
		section: 'users',
		keywords: 'your account admin me'
	}
];
