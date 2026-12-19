// SPDX-License-Identifier: AGPL-3.0-or-later
/* What somebody can find on their own profile. None of these is a preference: one renames the
 * account and the other two set a credential, so none of them is in the registry. */
import type { Searchable } from './search';

/** The sentence under the title: a guest several people share changes no sign-in here. */
export const PROFILE = {
	lede: "Change your username, password and PIN, and see where you're signed in.",
	ledeLookedAfter: "See who you're signed in as, and sign out of this browser."
};

/** The three blocks of the pane, by the words on their headings and in a search result alike. */
export const USERNAME = {
	name: 'Username',
	help: 'The username you sign in with.',
	lede: "Your username is only a label. Changing it signs nobody out, changes nothing you can see, and leaves every saved Site's cookies working."
};
export const PASSWORD = {
	name: 'Password',
	help: 'Change the password you sign in with.',
	ledeAdmin:
		'Changing it signs you out anywhere else you are signed in and keeps you signed in here. Your saved Site cookies are kept.',
	ledeGuest: 'Changing it keeps you signed in here.'
};
export const PIN = {
	name: 'PIN',
	help: 'Create or change the PIN that unlocks Hidden.',
	ledeSet: 'A PIN is set. Entering a new one replaces it.',
	ledeUnset:
		'No PIN yet. You need one before you can hide anything, because the PIN is what unlocks Hidden.',
	after:
		'The PIN unlocks Sift only while you are signed in. After Sift restarts or you sign out, you need your password.'
};
/* Who is signed in, as the pane's first row: the name, and what that kind of user can do. */
export const WHO = {
	label: 'Signed in as',
	admin: 'An admin. You can change every setting and add guests.',
	guest: 'A guest. You see what has been shared with you.'
};
/* "Other devices" is only a fact for somebody who could have any: for a guest it names sessions
   they do not have and cannot see, which reads as a warning about something. */
export const SIGN_OUT = {
	name: 'Sign out',
	row: 'Sign out of this browser',
	help: 'Sign out of this browser only, staying signed in everywhere else.',
	helpGuest: 'Sign out of this browser.',
	action: 'Sign out'
};

/* A code from an authenticator app, asked as well as the password from outside the network. */
export const CODES = {
	name: 'Sign-in codes',
	help: 'Ask for a code from an authenticator app as well as your password.',
	ledeOff:
		"Enter a code from an authenticator app as well as your password when you sign in from outside your network. The code changes every 30 seconds, so a password alone isn't enough.",
	ledeOffAdmin:
		"Enter a code from an authenticator app as well as your password when you sign in from outside your network. Until you turn this on, you can't sign in from outside your network at all.",
	ledeOn:
		'Signing in from outside your network asks for a code from your authenticator app as well as your password.',
	scan: 'Scan this with your authenticator app, or type the key into it. Then type the code the app shows.',
	left: 'Backup codes left',
	password: 'Your password',
	code: 'Code from the app',
	backup:
		'Each of these works once, in place of a code, if you lose your phone. They appear only now. Keep them somewhere safe, away from your phone.'
};

/* Every session of yours that is still signed in. */
export const DEVICES = {
	name: "Where you're signed in",
	help: "See every device signed in as you, and sign out any you don't recognize.",
	kinds: {
		app: 'Sift app',
		computer: 'Computer',
		phone: 'Phone',
		tablet: 'Tablet',
		remote: 'Remote',
		unknown: 'Unknown device'
	} as Record<string, string>,
	here: 'This device',
	/** Said of a device that signed in from outside your network, as the rest of Profile says it. */
	outside: 'From outside your network.',
	/** Under this device and the five used last: the rest, one press away. */
	all: (count: number) => `Show all ${count.toLocaleString()} devices`
};

/* A guest whose admin keeps one sign-in for several people. */
export const LOOKED_AFTER = 'Your admin looks after this sign-in.';

export const SEARCHABLE: Searchable[] = [
	{
		...CODES,
		key: 'profile.codes',
		section: 'profile',
		keywords:
			'two factor 2fa mfa totp authenticator app code one time backup codes security sign in from outside'
	},
	{
		name: CODES.left,
		key: 'profile.codes',
		section: 'profile',
		keywords: 'backup codes recovery codes lost phone left remaining'
	},
	{
		name: CODES.code,
		key: 'profile.codes',
		section: 'profile',
		keywords: 'authenticator code six digits totp one time'
	},
	{
		name: CODES.password,
		key: 'profile.codes',
		section: 'profile',
		keywords: 'password sign-in codes turn off set up'
	},
	{
		...DEVICES,
		key: 'profile.devices',
		section: 'profile',
		keywords: 'devices sessions signed in where sign out other browsers phones log out everywhere'
	},
	{
		...USERNAME,
		key: 'profile.name',
		section: 'profile',
		keywords: 'username rename change name login who am i your name'
	},
	{
		...PASSWORD,
		key: 'profile.password',
		section: 'profile',
		keywords: 'password credentials sign in security reset change'
	},
	{
		...PIN,
		key: 'profile.pin',
		section: 'profile',
		keywords: 'pin hidden vault private unhide unlock code digits passcode your pin'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: WHO.label,
		section: 'profile',
		keywords: 'signed in as who am i account admin guest'
	},
	{
		name: SIGN_OUT.name,
		section: 'profile',
		keywords: 'sign out log out logout leave'
	},
	{
		name: SIGN_OUT.row,
		key: 'profile.sign-out',
		section: 'profile',
		keywords: 'sign out this browser log out logout'
	}
];
