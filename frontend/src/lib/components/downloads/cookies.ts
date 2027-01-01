// SPDX-License-Identifier: AGPL-3.0-or-later

import type { components } from '$lib/api/schema';
import type { IconName } from '$lib/design/icons';
import { dayOf, sayAgo } from '$lib/shell/when';
import { counted } from '$lib/entity/entity-counts';

type CookieState = CookieRow['state'];

export type CookieRow = components['schemas']['ConnectionItem'];

export type CookiesRead = Pick<
	components['schemas']['SavedConnection'],
	'cookies' | 'domains' | 'expires_at' | 'expired'
> & {
	refused?: string;
};

export interface CookiesChecked {
	accepted: boolean;
	said: string;
}

export const STATE_WORD: Record<CookieState, string> = {
	saved: 'Cookies saved',
	ending_soon: 'Cookies expire soon',
	expired: 'Cookies expired',
	none: 'No cookies'
};

type CookieNeed = components['schemas']['SupportedSite']['cookies'];

interface NeedBadge {
	label: string;
	state: 'failed' | 'blocked' | 'queued';
	icon: IconName;
}

export const NEED_BADGE: Record<CookieNeed, NeedBadge> = {
	required: { label: 'Required', state: 'failed', icon: 'lock' },
	partial: { label: 'Sometimes required', state: 'blocked', icon: 'cookie' },
	not_needed: { label: 'Not required', state: 'queued', icon: 'playlist_add_check' }
};

export function siteMatches(typed: string, name: string, hosts: readonly string[]): boolean {
	const wanted = typed.trim().toLowerCase();
	if (!wanted) return true;
	return [name, ...hosts].some((one) => one.toLowerCase().includes(wanted));
}

export function saidAbout(row: CookieRow, now: number, site: string): string {
	if (row.state === 'none') return `No cookies saved for ${site}.`;
	const ends =
		row.expires_at === null
			? 'No expiry date.'
			: `${row.state === 'expired' ? 'Expired' : 'Expires'} ${dayOf(row.expires_at)}.`;
	const used =
		row.last_used_at === null ? 'Not used yet.' : `Last used ${sayAgo(row.last_used_at, now)}.`;
	return `${ends} ${used}`;
}

export function readIsGood(read: CookiesRead): boolean {
	return read.cookies > 0 && !read.expired;
}

export function readBack(read: CookiesRead, site: string): string {
	if (read.cookies === 0) {
		if (read.refused) return read.refused;
		return `This isn't a cookies file. Export one using a browser extension while you're signed in to ${site}.`;
	}
	if (read.expired) {
		return 'These cookies already expired. Open the Site in your browser, then export its cookies again.';
	}
	const count = `${counted(read.cookies)} ${read.cookies === 1 ? 'cookie' : 'cookies'}`;
	const where = read.domains.length > 0 ? ` for ${read.domains.join(', ')}` : '';
	const until =
		read.expires_at === null ? ', with no expiry date' : `, until ${dayOf(read.expires_at)}`;
	return `Read: ${count}${where}${until}`;
}
