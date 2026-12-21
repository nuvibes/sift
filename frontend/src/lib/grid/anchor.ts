/*
 * The row a wall is opened at, carried in the address. Honoured on ARRIVAL only; written with
 * `replaceState`, immediately, only while the screen is on show and nobody is navigating away.
 */

import { replaceState } from '$app/navigation';
import { navigating, page, type ReadonlyURL } from '$app/state';

import { noteAddress } from '$lib/shell/navigation.svelte';

export const ANCHOR = 'from';

/** WHERE that row was; the server reads it only when the row is gone (`resume_at`). */
export const NEAR = 'near';

export interface Anchor {
	from: string;
	/** Null for an address written before `near` existed. */
	near: number | null;
}

/** A started navigation has not settled; skipped, not queued. */
function leaving(): boolean {
	return navigating.to !== null;
}

/** The address as the BROWSER has it: `page.url` stays at arrival after a `replaceState`. */
function inTheBar(url: ReadonlyURL): ReadonlyURL {
	try {
		const live = new URL(window.location.href);
		return live.pathname === url.pathname ? live : url;
	} catch {
		return url;
	}
}

/** Read ONCE, when the screen first settles; `near` counts only beside a `from`. */
export function anchorIn(url: ReadonlyURL): Anchor | null {
	const from = url.searchParams.get(ANCHOR);
	if (!from) return null;
	return { from, near: offsetIn(url.searchParams.get(NEAR)) };
}

function offsetIn(raw: string | null): number | null {
	if (raw === null || !/^\d{1,9}$/.test(raw)) return null;
	return Number(raw);
}

/**
 * Written once the page has landed; a row with no id is not written. `path` is captured at mount.
 */
export function rememberAnchor(
	url: ReadonlyURL,
	path: string,
	id: string | null | undefined,
	near: number
): void {
	if (url.pathname !== path || !id || leaving()) return;
	// The top of a wall is no place at all: an address kept there opens at whatever is first then.
	if (near === 0) return forgetAnchor(url, path);
	const now = inTheBar(url);
	const wanted = new URL(now.href);
	wanted.searchParams.set(ANCHOR, id);
	if (Number.isInteger(near) && near >= 0) wanted.searchParams.set(NEAR, String(near));
	else wanted.searchParams.delete(NEAR);
	// A write to where you already are still costs a history entry.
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

/**
 * Not a navigation; `page.url` never moves, so the recorder (`noteAddress`) is told directly. The
 * router writes the entry once its promise settles, so the stamp is corrected after that.
 */
async function write(wanted: URL): Promise<void> {
	noteAddress(wanted);
	await replaceState(here(wanted), page.state);
	recordOnEntry();
}

const ROUTERS_RECORD = 'sveltekit:metadata';

/**
 * SvelteKit stamps a shallow entry with the stale `page.url` (`pageUrl`); this copies the bar into
 * the stamp. Entries without one are the router's own navigations and are left alone.
 */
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
	} catch {
		// A browser that refuses history writes refused the one above.
	}
}

/** A path, since Sift is reached through proxies and an origin the router refuses. */
function here(url: URL): string {
	return `${url.pathname}${url.search}`;
}

/**
 * A page size and either where to start or which row to start AT, never both (`CardPaging.query`).
 */
export type PageAsk =
	{ limit: number; offset: number } | { limit: number; from: string; near?: number | null };

export function asked(page: PageAsk): Record<string, string> {
	if (!('from' in page)) return { limit: String(page.limit), offset: String(page.offset) };
	const ask: Record<string, string> = { limit: String(page.limit), from: page.from };
	if (page.near !== undefined && page.near !== null) ask.near = String(page.near);
	return ask;
}
