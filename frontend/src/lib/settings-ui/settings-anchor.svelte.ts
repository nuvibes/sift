import { requestsInFlight } from '$lib/api/client';
import { motion } from '$lib/shell/motion.svelte';
import type { SettingEntry } from '$lib/settings-ui/settings';
import type { components } from '$lib/api/schema';
import { toasts } from '$lib/shell/toasts.svelte';
import { place, type ToastWords } from '$lib/components/common/toast-pieces';
import { byName, drilldown } from '$lib/settings-ui/drilldown.svelte';

export const RING_MS = 2000;

const LOOK_EVERY_MS = 50;

const DRAW_MS = 16;

const SETTLED_MS = 2000;

const CEILING_MS = 60_000;

const FOLLOW_MS = 15_000;

const TAKING_OVER = ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const;

export const ROW_NOT_FOUND = "That setting isn't on this page. Search Settings to find it.";

export const NOTHING_TO_DELETE =
	"Sift hasn't processed any files yet, so there's nothing to delete.";

interface NotDrawn {
	because: ToastWords;
	near?: string;
}

const explainers = new Set<(key: string) => NotDrawn | null>();

export function explainAbsentRows(explain: (key: string) => NotDrawn | null): () => void {
	explainers.add(explain);
	return () => {
		explainers.delete(explain);
	};
}

export function hiddenWhile(row: string, choice: string, answer: string): string {
	return `\u201c${row}\u201d is hidden while \u201c${choice}\u201d is set to \u201c${answer}\u201d.`;
}

type TaskWhenFacts = Pick<
	components['schemas']['TaskView'],
	'title' | 'setting_keys' | 'drawn_keys' | 'when' | 'whens' | 'cadence' | 'when_key'
>;

export function hiddenByTaskWhen(
	key: string,
	tasks: readonly TaskWhenFacts[],
	labelOf: (key: string) => string | undefined,
	whenLabel: (value: string, label: string) => string
): NotDrawn | null {
	const task = tasks.find((one) => one.setting_keys.includes(key) && !one.drawn_keys.includes(key));
	const label = labelOf(key);
	if (!task || !label) return null;
	const chosen = task.whens.find((one) => one.value === task.when);
	const answer = chosen ? whenLabel(chosen.value, chosen.label) : task.cadence;
	return { because: hiddenWhile(label, task.title, answer), near: task.when_key };
}

export function drawnOn(row: string, screen: { href: string; label: string }): NotDrawn {
	return { because: [`\u201c${row}\u201d is set on `, place(screen.label, screen.href)] };
}

export function hiddenBy(
	row: SettingEntry | undefined,
	choice: SettingEntry | undefined,
	value: unknown
): string | null {
	if (!row?.label || !choice?.label) return null;
	const at = (choice.choices ?? []).indexOf(value);
	const answer = choice.choice_labels?.[at] ?? String(value);
	return hiddenWhile(row.label, choice.label, answer);
}

function whyNotDrawn(key: string): NotDrawn | null {
	for (const explain of explainers) {
		const why = explain(key);
		if (why) return why;
	}
	return null;
}

function paneOnScreen(): Element | null {
	return document.querySelector('.section-body');
}

const FOUND = 'siftFound';

let clearRing: ReturnType<typeof setTimeout> | undefined;
let hunting: ReturnType<typeof setInterval> | undefined;
let letGo: (() => void) | undefined;
let abandon: (() => void) | undefined;

function callOff(): void {
	if (clearRing !== undefined) clearTimeout(clearRing);
	if (hunting !== undefined) clearInterval(hunting);
	clearRing = undefined;
	hunting = undefined;
	abandon?.();
	abandon = undefined;
	letGo?.();
	letGo = undefined;
	if (typeof document === 'undefined') return;
	for (const lit of document.querySelectorAll<HTMLElement>('[data-sift-found]')) {
		delete lit.dataset[FOUND];
	}
}

function unhide(row: HTMLElement): boolean {
	let changed = false;
	for (let at = row.parentElement; at; at = at.parentElement) {
		if (at instanceof HTMLDetailsElement && !at.open) {
			at.open = true;
			changed = true;
		}
	}
	if (row.closest('.section-body.away')) {
		drilldown.close();
		changed = true;
	}
	return changed;
}

const DOOR = '[data-setting-door] [aria-haspopup="menu"]';

let pressingDoor = false;

function openDoor(row: HTMLElement): void {
	const door = row.querySelector<HTMLButtonElement>(DOOR);
	if (door === null || door.disabled || door.getAttribute('aria-expanded') === 'true') return;
	pressingDoor = true;
	try {
		door.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
		);
	} finally {
		pressingDoor = false;
	}
}

function show(row: HTMLElement): void {
	row.scrollIntoView({ behavior: motion.reduced ? 'auto' : 'smooth', block: 'center' });
	row.dataset[FOUND] = '';
	if (clearRing !== undefined) clearTimeout(clearRing);
	clearRing = setTimeout(() => {
		delete row.dataset[FOUND];
		clearRing = undefined;
	}, RING_MS);
}

function scrollerOf(row: HTMLElement): Element {
	for (let at = row.parentElement; at; at = at.parentElement) {
		if (/(auto|scroll)/.test(getComputedStyle(at).overflowY)) return at;
	}
	return document.scrollingElement ?? document.documentElement;
}

function placeOf(row: HTMLElement, scroller: Element): number {
	const edge = scroller === document.scrollingElement ? 0 : scroller.getBoundingClientRect().top;
	return row.getBoundingClientRect().top - edge + scroller.scrollTop;
}

function point(row: HTMLElement): void {
	show(row);
	follow(row);
	openDoor(row);
}

function follow(row: HTMLElement): void {
	const scroller = scrollerOf(row);
	const pane = paneOnScreen();
	const section = row.closest<HTMLElement>('.section-body')?.dataset.section;
	let place = placeOf(row, scroller);
	let height = row.getBoundingClientRect().height;
	let drawn = 0;
	let seen = 0;
	const watcher = new MutationObserver(() => (drawn += 1));
	if (pane !== null) watcher.observe(pane, { childList: true, subtree: true });
	const began = Date.now();
	let quietSince = began;
	const stop = () => {
		watcher.disconnect();
		clearInterval(ticking);
		for (const kind of TAKING_OVER) window.removeEventListener(kind, takenOver, true);
		if (letGo === stop) letGo = undefined;
	};
	const takenOver = () => {
		if (!pressingDoor) stop();
	};
	const ticking = setInterval(() => {
		const now = Date.now();
		if (paneOnScreen() === null || now - began >= FOLLOW_MS) return stop();
		if (!row.isConnected) {
			stop();
			const real = row.id === '' ? null : rowOn(row.id, section);
			if (real !== null) point(real);
			return;
		}
		const moved = placeOf(row, scroller);
		const tall = row.getBoundingClientRect().height;
		if (moved !== place || tall !== height) {
			place = moved;
			height = tall;
			show(row);
		}
		const busy = requestsInFlight() || drawn !== seen;
		seen = drawn;
		if (busy) quietSince = now;
		else if (now - quietSince >= SETTLED_MS) stop();
	}, LOOK_EVERY_MS);
	for (const kind of TAKING_OVER) window.addEventListener(kind, takenOver, true);
	letGo = stop;
}

function rowOn(key: string, section: string | undefined): HTMLElement | null {
	const fits = (row: HTMLElement): boolean => {
		const pane = row.closest<HTMLElement>('.section-body');
		return section === undefined || !pane?.dataset.section || pane.dataset.section === section;
	};
	const first = document.getElementById(key);
	if (first === null || fits(first)) return first;
	for (const row of document.querySelectorAll<HTMLElement>('[id]')) {
		if (row.id === key && row !== first && fits(row)) return row;
	}
	return null;
}

export function revealSetting(key: string, section?: string): Promise<boolean> {
	if (typeof document === 'undefined') return Promise.resolve(false);
	callOff();

	return new Promise<boolean>((resolve) => {
		let drawn = 0;
		let watching: Element | null = null;
		const watcher = new MutationObserver(() => (drawn += 1));

		let answered = false;
		const answer = (found: boolean) => {
			if (answered) return;
			answered = true;
			watcher.disconnect();
			if (hunting !== undefined) clearInterval(hunting);
			hunting = undefined;
			abandon = undefined;
			resolve(found);
		};
		abandon = () => answer(false);

		let target = key;
		let said: NotDrawn | null = null;

		const look = (): boolean => {
			drilldown.reveal(target, section);
			const row = rowOn(target, section);
			if (!row) return said === null && explained();
			ring(row);
			if (said !== null) toasts.show(said.because);
			answer(true);
			return true;
		};

		const ring = (row: HTMLElement) => {
			if (unhide(row)) {
				clearRing = setTimeout(() => point(row), DRAW_MS);
			} else {
				point(row);
			}
		};

		const explained = (): boolean => {
			if (paneOnScreen() === null || requestsInFlight()) return false;
			const why = whyNotDrawn(key);
			if (why === null) return false;
			if (why.near === undefined) {
				toasts.show(why.because);
				answer(false);
				return true;
			}
			target = why.near;
			said = why;
			return look();
		};

		if (look()) return;

		const began = Date.now();
		let idleSince: number | null = null;
		let lastDrawn = drawn;
		hunting = setInterval(() => {
			if (look()) return;
			const now = Date.now();
			const pane = paneOnScreen();
			if (pane === null && watching !== null) {
				answer(false);
				return;
			}
			if (pane !== null && pane !== watching) {
				watcher.disconnect();
				watcher.observe(pane, { childList: true, subtree: true });
				watching = pane;
				drawn += 1;
			}
			const changed = drawn !== lastDrawn;
			lastDrawn = drawn;
			const loading = pane === null || requestsInFlight() || changed;
			idleSince = loading ? null : (idleSince ?? now);
			const settled = idleSince !== null && now - idleSince >= SETTLED_MS;
			if (settled || now - began >= CEILING_MS) {
				answer(false);
				if (said !== null) toasts.show(said.because);
				else if (pane !== null) toasts.show(ROW_NOT_FOUND);
			}
		}, LOOK_EVERY_MS);
	});
}

function plain(text: string | null | undefined): string {
	return (text ?? '')
		.toLowerCase()
		.replace(/[^\p{L}\p{N}]+/gu, ' ')
		.trim();
}

const NAMED = ['h2, h3', 'summary, legend, .name'] as const;

const HOLDS_A_NAME = '.section-heading, .row, summary';

function namedOn(name: string, section: string | undefined): HTMLElement | null {
	const wanted = plain(name);
	if (wanted === '') return null;
	const pages = document.querySelectorAll<HTMLElement>('.sub-page, .section-body');
	for (const names of NAMED) {
		for (const page of pages) {
			const at = page.dataset.section;
			if (section !== undefined && at && at !== section) continue;
			for (const one of page.querySelectorAll<HTMLElement>(names)) {
				if (plain(one.textContent) === wanted) {
					return one.closest<HTMLElement>(HOLDS_A_NAME) ?? one;
				}
			}
		}
	}
	return null;
}

export function revealNamed(name: string, section?: string): Promise<boolean> {
	if (typeof document === 'undefined') return Promise.resolve(false);
	callOff();

	return new Promise<boolean>((resolve) => {
		let answered = false;
		const answer = (found: boolean) => {
			if (answered) return;
			answered = true;
			if (hunting !== undefined) clearInterval(hunting);
			hunting = undefined;
			abandon = undefined;
			resolve(found);
		};
		abandon = () => answer(false);

		const look = (): boolean => {
			drilldown.reveal(byName(name));
			const place = namedOn(name, section);
			if (!place) return false;
			if (unhide(place)) clearRing = setTimeout(() => point(place), DRAW_MS);
			else point(place);
			answer(true);
			return true;
		};

		if (look()) return;

		const began = Date.now();
		let idleSince: number | null = null;
		let mounted = false;
		hunting = setInterval(() => {
			if (look()) return;
			const now = Date.now();
			const pane = paneOnScreen();
			if (pane === null && mounted) return answer(false);
			mounted = mounted || pane !== null;
			const loading = pane === null || requestsInFlight();
			idleSince = loading ? null : (idleSince ?? now);
			const settled = idleSince !== null && now - idleSince >= SETTLED_MS;
			if (settled || now - began >= CEILING_MS) answer(false);
		}, LOOK_EVERY_MS);
	});
}
