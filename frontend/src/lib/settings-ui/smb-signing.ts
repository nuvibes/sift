// SPDX-License-Identifier: AGPL-3.0-or-later
/* Windows' signing requirement for network shares, as the desktop app reads and changes it
 * (`desktop/src/signing.ts`): the words, what an answer says, and when the reminder is owed.
 * Changed only in the Sift app's window on the computer running Sift, by an admin. */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { readServerDesktop, reachesServer } from '$lib/desktop/server-shell';

type SigningState = 'required' | 'not_required' | 'unknown';

export interface SigningReport {
	state: SigningState;
	/** Turned off from Sift on this PC, and still off. */
	offFromSift: boolean;
	/** Somebody chose Keep it off: no reminder until it is next turned off from Sift. */
	keptOff: boolean;
	/** Whether any library folder is on a network share. */
	shares: boolean;
}

export interface SigningChange {
	/** `password`: turning it off was asked with no password given again just before. */
	outcome: 'changed' | 'refused' | 'canceled' | 'not_held' | 'password' | 'unavailable';
	/** What Windows says after it, read back. */
	state: SigningState;
}

interface SigningBridge {
	smbSigning: (folders: string[]) => Promise<SigningReport | null>;
	setSmbSigning: (on: boolean) => Promise<SigningChange>;
	/** Keep it off, where the app has it. */
	keepSmbSigningOff: (() => Promise<boolean>) | null;
}

/** The two verbs, where this window has them: the app on the computer running Sift, never a browser
 *  and never a window showing Sift on another computer. */
export function signingBridge(): SigningBridge | null {
	const sift = typeof window === 'undefined' ? undefined : window.sift;
	const read = sift?.smbSigning;
	const change = sift?.setSmbSigning;
	if (typeof read !== 'function' || typeof change !== 'function') return null;
	const keep = sift?.keepSmbSigningOff;
	return {
		smbSigning: read,
		setSmbSigning: change,
		keepSmbSigningOff: typeof keep === 'function' ? keep : null
	};
}

async function libraryRoots(): Promise<components['schemas']['RootView'][]> {
	return (await api.get<components['schemas']['RootsView']>('/library/roots')).roots;
}

/** The library folders' paths, as the server lists them. */
export async function libraryFolders(): Promise<string[]> {
	return (await libraryRoots()).map((root) => root.path);
}

/** Whether the app on the computer running Sift offers signing while this window cannot: the app
 *  runs there (it is a Windows app), and the server knows a library folder is on a share. */
export async function setInTheAppThere(): Promise<boolean> {
	if (!reachesServer(await readServerDesktop())) return false;
	return (await libraryRoots()).some((root) => root.kind === 'nas');
}

/** Once a day while the window stays open, besides each start of it. */
export const REMIND_EVERY_MS = 24 * 60 * 60 * 1000;

/** Whether to remind: only when it is off now, was turned off from Sift, and nobody chose to keep
 *  it off. */
export function reminderOwed(report: SigningReport | null): boolean {
	return (
		report !== null && report.state === 'not_required' && report.offFromSift && !report.keptOff
	);
}

export const COPY = {
	heading: 'Signing on network shares',
	help: 'Turn off signing if large files on a network share open slowly. Only do this on a network you trust.',
	/* In a window that cannot change it, in the row's place. */
	inTheApp:
		'You can only change this in the Sift app on the computer running Sift, because Windows asks for permission there.',
	what: 'Signing stops other people on your network from changing files while Windows transfers them. Windows currently requires it from every NAS or computer it opens files from.',
	whole:
		'This applies to the whole computer and every NAS or computer it opens files from, not only Sift. Only do this on a network you trust.',
	speed:
		"This can make large files transfer faster, especially to a slow NAS. It doesn't make much difference for photos.",
	reconnect:
		'This applies the next time Windows connects to a network share. Restart the computer running Sift to make sure.',
	nas: "Some NAS devices always require signing, and this setting doesn't change that.",
	state: {
		required: 'Signing is required.',
		not_required: "Signing isn't required.",
		unknown: "Sift couldn't check whether Windows requires signing."
	} satisfies Record<SigningState, string>,
	turnOff: 'Turn signing off',
	turnOn: 'Turn signing on',
	turnBackOn: 'Turn signing back on',
	stillOff:
		"Signing on network shares is off for the whole computer. Turn it back on when you're done.",
	reminder: 'Signing on network shares is still off for the whole computer.',
	dismiss: 'Dismiss',
	keepOff: 'Keep signing off',
	passwordWhy: 'You need to enter your password each time you turn signing off.',
	passwordSaid: 'You need to enter your password to turn signing off. Nothing was changed.',
	nothingChanged: 'Nothing was changed.'
} as const;

/** What a change asked says, from what Windows says after it, never from what was asked. */
export function changeSaid(change: SigningChange): string {
	if (change.outcome === 'changed') {
		return change.state === 'required'
			? 'Signing is required again.'
			: `Signing is off. ${COPY.reconnect}`;
	}
	if (change.outcome === 'not_held') {
		const now = change.state === 'unknown' ? COPY.state.unknown : COPY.state[change.state];
		return `${now} Windows didn't keep the change. If your organization manages this PC, it may have changed it back.`;
	}
	if (change.outcome === 'password') return COPY.passwordSaid;
	return COPY.nothingChanged;
}
