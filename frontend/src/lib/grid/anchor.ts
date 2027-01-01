import { replaceState } from '$app/navigation';
import { navigating, page, type ReadonlyURL } from '$app/state';

import { noteAddress } from '$lib/shell/navigation.svelte';

export const ANCHOR = 'from';

export const NEAR = 'near';

export interface Anchor {
	from: string;
	near: number | null;
}

function leaving(): boolean {
	return navigating.to !== null;
}

function inTheBar(url: ReadonlyURL): ReadonlyURL {
	try {
		const live = new URL(window.location.href);
		return live.pathname === url.pathname ? live : url;
	} catch {
		return url;
	}
}

export function anchorIn(url: ReadonlyURL): Anchor | null {
	const from = url.searchParams.get(ANCHOR);
	if (!from) return null;
	return { from, near: offsetIn(url.searchParams.get(NEAR)) };
}

function offsetIn(raw: string | null): number | null {
	if (raw === null || !/^\d{1,9}$/.test(raw)) return null;
	return Number(raw);
}

export function rememberAnchor(
	url: ReadonlyURL,
	path: string,
	id: string | null | undefined,
	near: number
): void {
	if (url.pathname !== path || !id || leaving()) return;
	if (near === 0) return forgetAnchor(url, path);
	const now = inTheBar(url);
	const wanted = new URL(now.href);
	wanted.searchParams.set(ANCHOR, id);
	if (Number.isInteger(near) && near >= 0) wanted.searchParams.set(NEAR, String(near));
	else wanted.searchParams.delete(NEAR);
	if (wanted.href === now.href) return;
	void write(wanted);
}

export function forgetAnchor(url: ReadonlyURL, path: string): void {
	if (url.pathname !== path || leaving()) return;
	const now = inTheBar(url);
	if (!now.searchParams.has(ANCHOR) && !now.searchParams.has(NEAR)) return;
	const wanted = new URL(now.href);
	wanted.searchParams.delete(ANCHOR);
	wanted.searchParams.delete(NEAR);
	void write(wanted);
}

async function write(wanted: URL): Promise<void> {
	noteAddress(wanted);
	await replaceState(here(wanted), page.state);
	recordOnEntry();
}

const ROUTERS_RECORD = 'sveltekit:metadata';

// quirk: SvelteKit stamps a shallow history entry with a stale page.url
function recordOnEntry(): void {
	try {
		const kept = history.state as Record<string, unknown> | null;
		const record = kept?.[ROUTERS_RECORD];
		if (!kept || typeof record !== 'object' || record === null || !('pageUrl' in record)) return;
		history.replaceState(
			{ ...kept, [ROUTERS_RECORD]: { ...record, pageUrl: window.location.href } },
			'',
			window.location.href
		);
	} catch {}
}

function here(url: URL): string {
	return `${url.pathname}${url.search}`;
}

export type PageAsk =
	{ limit: number; offset: number } | { limit: number; from: string; near?: number | null };

export function asked(page: PageAsk): Record<string, string> {
	if (!('from' in page)) return { limit: String(page.limit), offset: String(page.offset) };
	const ask: Record<string, string> = { limit: String(page.limit), from: page.from };
	if (page.near !== undefined && page.near !== null) ask.near = String(page.near);
	return ask;
}
