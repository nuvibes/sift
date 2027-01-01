// SPDX-License-Identifier: AGPL-3.0-or-later

import { goto } from '$app/navigation';
import type { ReadonlyURL } from '$app/state';

const CAME_FROM = 'sift:came-from';
const HERE = 'sift:here';

class CameFrom {
	addressOf(path: string): string | null {
		const previous = read(CAME_FROM);
		if (
			previous === null ||
			previous.origin !== window.location.origin ||
			previous.pathname !== path
		) {
			return null;
		}
		return `${previous.pathname}${previous.search}`;
	}

	leadsTo(path: string): boolean {
		return this.addressOf(path) !== null;
	}

	stepsBackTo(path: string): number | null {
		const record = browserHistory();
		const here = record?.currentEntry;
		if (!record || !here) return null;
		const herePath = pathOf(here.url);
		if (herePath === null) return null;
		const entries = record.entries();
		for (let at = here.index - 1; at >= 0; at -= 1) {
			const there = pathOf(entries[at]?.url ?? null);
			if (there === null) return null;
			if (there === herePath) continue;
			return there === path ? here.index - at : null;
		}
		return null;
	}
}

export function returnTo(event: MouseEvent, href: string): void {
	if (event.defaultPrevented || event.button !== 0) return;
	if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
	const way = wayBackTo(href);
	if (way === null) return;
	event.preventDefault();
	void take(way);
}

export async function leaveFor(href: string): Promise<void> {
	await take(wayBackTo(href) ?? { address: href });
}

type WayBack = { steps: number } | { address: string };

function wayBackTo(href: string): WayBack | null {
	const steps = cameFrom.stepsBackTo(href);
	if (steps !== null) return { steps };
	const remembered = cameFrom.addressOf(href);
	return remembered === null ? null : { address: remembered };
}

async function take(way: WayBack): Promise<void> {
	if ('steps' in way) {
		history.go(-way.steps);
		return;
	}
	await goto(way.address);
}

interface EntryRecord {
	url: string | null;
	index: number;
}

interface TabRecord {
	currentEntry: EntryRecord | null;
	entries(): EntryRecord[];
}

function browserHistory(): TabRecord | null {
	const found = (globalThis as { navigation?: Partial<TabRecord> }).navigation;
	return found && typeof found.entries === 'function' ? (found as TabRecord) : null;
}

function pathOf(url: string | null): string | null {
	if (!url) return null;
	try {
		const parsed = new URL(url);
		return parsed.origin === window.location.origin ? parsed.pathname : null;
	} catch {
		return null;
	}
}

export const cameFrom = new CameFrom();

const FILES_WALL = '/browse';
const FILES_LEFT = 'sift:files-left';

export function filesWallSearch(): string {
	const left = read(FILES_LEFT);
	return left !== null && left.origin === window.location.origin ? left.search : '';
}

export function noteAddress(url: ReadonlyURL): void {
	if (firstPath === null) firstPath = url.pathname;
	else if (url.pathname !== firstPath) movedOn = true;
	if (url.pathname === FILES_WALL) write(FILES_LEFT, url);
	const here = read(HERE);
	if (here && here.pathname === url.pathname) {
		write(HERE, url);
		return;
	}
	if (here) write(CAME_FROM, here);
	write(HERE, url);
}

let firstPath: string | null = null;
let movedOn = false;

export function isFirstScreen(url: ReadonlyURL): boolean {
	return firstPath === null || (!movedOn && url.pathname === firstPath);
}

export function forgetScreensForTests(): void {
	firstPath = null;
	movedOn = false;
}

function read(key: string): URL | null {
	try {
		const kept = sessionStorage.getItem(key);
		return kept ? new URL(kept) : null;
	} catch {
		return null;
	}
}

function write(key: string, url: ReadonlyURL): void {
	try {
		sessionStorage.setItem(key, url.href);
	} catch {}
}
