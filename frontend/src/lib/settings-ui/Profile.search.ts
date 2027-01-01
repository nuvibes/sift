// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const PROFILE = {
	lede: "Change your username, password or PIN, and see where you're signed in.",
	ledeLookedAfter: 'See your username, change your PIN or sign out.'
};

export const USERNAME = {
	name: 'Username',
	help: 'Change the username you sign in with.',
	lede: "Change your username. This doesn't sign you out or affect your saved cookies."
};
export const PASSWORD = {
	name: 'Password',
	help: 'Change the password you sign in with.',
	ledeAdmin: 'This signs you out everywhere except here. Your saved cookies still work.',
	ledeGuest: "This doesn't sign you out here."
};
export const PIN = {
	name: 'PIN',
	help: 'Create or change the PIN that unlocks Hidden.',
	ledeSet: 'You need your PIN to unlock Hidden. Enter a new one to replace it.',
	ledeUnset: 'No PIN yet. Create one before you hide anything.',
	after:
		"Your PIN only unlocks Sift while you're signed in. After you sign out or Sift restarts, you need your password."
};
export const WHO = {
	label: 'Signed in as',
	admin: "You're an admin. You can change every setting and add guests.",
	guest: "You're a guest. You can see what an admin shared with you."
};
export const SIGN_OUT = {
	name: 'Sign out',
	row: 'Sign out of this browser',
	help: 'Sign out of this browser only.',
	helpGuest: 'Sign out of this browser.',
	action: 'Sign out'
};

export const CODES = {
	name: 'Sign-in codes',
	help: 'Use a code from an authenticator app as well as your password.',
	ledeOff:
		"When you sign in from outside your network, you also need a code from your authenticator app. The code changes every 30 seconds, so your password alone isn't enough.",
	ledeOffAdmin:
		"When you sign in from outside your network, you also need a code from your authenticator app. You can't sign in from outside your network until you turn this on.",
	ledeOn:
		'Signing in from outside your network asks for a code from your authenticator app as well as your password.',
	scan: 'Scan the QR code with your authenticator app, or enter the key in the app. Then enter the code from the app here.',
	left: 'Backup codes left',
	password: 'Your password',
	code: 'Code from the app',
	backup:
		'If you lose your phone, you can use each backup code once to sign in. Save them somewhere safe now, because Sift only shows them once.'
};

export const DEVICES = {
	name: "Where you're signed in",
	help: "See every device you're signed in on, and sign out any you don't recognize.",
	kinds: {
		app: 'Sift app',
		computer: 'Computer',
		phone: 'Phone',
		tablet: 'Tablet',
		remote: 'Remote',
		unknown: 'Unknown device'
	} as Record<string, string>,
	here: 'This device',
	outside: 'From outside your network.',
	noun: 'devices'
};

export const LOOKED_AFTER =
	'An admin manages how you sign in. Ask them to change your username or password.';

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
