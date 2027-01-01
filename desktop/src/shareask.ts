// SPDX-License-Identifier: AGPL-3.0-or-later

import { BrowserWindow, dialog, type WebContents } from 'electron';

import { log } from './log';

export interface AllowedShare {
	origin: string;
	share: string;
}

export interface ShareBook {
	answer(origin: string, share: string): boolean | null;
	keep(origin: string, share: string, allowed: boolean): void;
}

const SHOWABLE = /^\\\\[a-z0-9.-]{1,253}\\[^\\/\p{C}]{1,80}$/u;

export function shareOf(named: string): string | null {
	const parts = named.split('\\');
	if (parts.length < 5 || parts[0] !== '' || parts[1] !== '') return null;
	const share = `\\\\${parts[2]}\\${parts[3]}`.toLowerCase();
	return SHOWABLE.test(share) ? share : null;
}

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

export function withoutServer(allowed: readonly AllowedShare[], origin: string): AllowedShare[] {
	return allowed.filter((one) => one.origin !== origin);
}

export function isAllowedShare(v: unknown): v is AllowedShare {
	if (typeof v !== 'object' || v === null) return false;
	const o = v as Record<string, unknown>;
	return typeof o.origin === 'string' && typeof o.share === 'string';
}

const asking = new Map<string, Promise<boolean>>();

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
		message: `Open files directly from ${share}?`,
		detail:
			`${origin} says its files are on this network share. Windows signs in to it ` +
			'as you to open a file. Only allow this if you trust that Sift.',
		buttons: ['Not now', 'Open from the network share'],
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
