// SPDX-License-Identifier: AGPL-3.0-or-later
/* Whether a Sift on another computer may send this one to a network share it names. Opening a
 * file on a share signs this computer in there, so each share is asked about once, here. */

import { BrowserWindow, dialog, type WebContents } from 'electron';

import { log } from './log';

/** A share a server was allowed to name, as saved. */
export interface AllowedShare {
	/** The server that named it, e.g. "http://192.168.1.20:5171". */
	origin: string;
	/** The share, e.g. "\\\\nas\\media", in lower case. */
	share: string;
}

/** What is known about the shares each server may name. */
export interface ShareBook {
	/** True or false as somebody answered; null when nobody has been asked. */
	answer(origin: string, share: string): boolean | null;
	keep(origin: string, share: string, allowed: boolean): void;
}

/* A share's name goes into a dialog, so it is short and holds only what a name on screen can. */
const SHOWABLE = /^\\\\[a-z0-9.-]{1,253}\\[^\\/\p{C}]{1,80}$/u;

/** The `\\host\share` a path is on, in lower case, or null for one that cannot be shown. */
export function shareOf(named: string): string | null {
	const parts = named.split('\\');
	if (parts.length < 5 || parts[0] !== '' || parts[1] !== '') return null;
	const share = `\\\\${parts[2]}\\${parts[3]}`.toLowerCase();
	return SHOWABLE.test(share) ? share : null;
}

/** The saved yes answers, and the no answers of this run, behind one book. */
export function shareBook(
	saved: () => readonly AllowedShare[],
	save: (allowed: AllowedShare[]) => void
): ShareBook {
	const refused = new Set<string>();
	const key = (origin: string, share: string): string => `${origin} ${share}`;
	return {
		answer(origin, share) {
			if (saved().some((one) => one.origin === origin && one.share === share)) return true;
			return refused.has(key(origin, share)) ? false : null;
		},
		keep(origin, share, allowed) {
			if (!allowed) {
				refused.add(key(origin, share));
				return;
			}
			refused.delete(key(origin, share));
			if (this.answer(origin, share) !== true) save([...saved(), { origin, share }]);
		}
	};
}

/** The shares one server may no longer name: its entries go when the server is forgotten. */
export function withoutServer(allowed: readonly AllowedShare[], origin: string): AllowedShare[] {
	return allowed.filter((one) => one.origin !== origin);
}

export function isAllowedShare(v: unknown): v is AllowedShare {
	if (typeof v !== 'object' || v === null) return false;
	const o = v as Record<string, unknown>;
	return typeof o.origin === 'string' && typeof o.share === 'string';
}

/* The questions on screen now, so one share is never asked about twice at once. */
const asking = new Map<string, Promise<boolean>>();

/** Whether this server may use this share: the kept answer, or the person's, asked once. */
export async function mayUseShare(
	book: ShareBook,
	contents: WebContents,
	origin: string,
	share: string
): Promise<boolean> {
	const known = book.answer(origin, share);
	if (known !== null) return known;
	const key = `${origin} ${share}`;
	const open = asking.get(key);
	if (open !== undefined) return open;
	const asked = ask(contents, origin, share)
		.then((allowed) => {
			book.keep(origin, share, allowed);
			log.info('share.answered', { origin, share, allowed });
			return allowed;
		})
		.finally(() => asking.delete(key));
	asking.set(key, asked);
	return asked;
}

async function ask(contents: WebContents, origin: string, share: string): Promise<boolean> {
	const window = BrowserWindow.fromWebContents(contents);
	const options = {
		type: 'question' as const,
		title: 'Open files from a network share',
		message: `Open files straight from ${share}?`,
		detail:
			`The Sift at ${origin} says its files are on this share, and Windows signs in to the share ` +
			'as you to open a file. Open from the share only if you trust that Sift.',
		buttons: ['Not now', 'Open from the share'],
		defaultId: 0,
		cancelId: 0,
		noLink: true
	};
	const { response } =
		window === null
			? await dialog.showMessageBox(options)
			: await dialog.showMessageBox(window, options);
	return response === 1;
}
