import type { Attachment } from 'svelte/attachments';
import type { Component, Snippet } from 'svelte';
import { untrack } from 'svelte';
import { page } from '$app/state';
import { PHONE_WIDTH } from '$lib/components/common/phone-width.svelte';
import { LEAVE_MS, inTheGap } from '$lib/components/common/popover-leave.svelte';
import type { IconName } from '$lib/design/icons';
import type { Subject } from './facet-labels';
import type { Verb } from '$lib/components/common/verbs';
import type { NarrowedToUsername } from '$lib/grid/grid.svelte';

export interface SortChoice {
	value: string;
	label: string;
	action?: boolean;
	disabled?: boolean;
	note?: string;
	tooltip?: string;
}

export interface Narrowing {
	read: () => URLSearchParams;
	write: (next: URLSearchParams) => void;
	written?: () => URLSearchParams;
	choose?: (next: URLSearchParams) => void;
	pointing?: Pointing;
	within?: () => URLSearchParams;
}

export type Pointing = {
	onmouseenter: (event?: Event) => void;
	onmouseleave: () => void;
	onfocus: (event?: Event) => void;
	onblur: () => void;
	[key: symbol]: Attachment;
};

type Capability = true | string;

export function ordersOffered(sorts: readonly SortChoice[] | string | undefined): SortChoice[] {
	return Array.isArray(sorts) ? [...sorts] : [];
}

export function ableTo(capability: Capability | undefined): boolean {
	return capability === true;
}

export const NOT_HERE = {
	filter: "There's nothing to filter on this page",
	sort: "There's nothing to sort on this page",
	resize: "There's nothing to resize on this page",
	play: "There's nothing to preview on this page"
} as const;

export function whyNot(capability: Capability | undefined, fallback: string): string {
	return typeof capability === 'string' ? capability : fallback;
}

interface BarPanel {
	id: string;
	icon: IconName;
	label: string;
	content: Component<Record<string, never>>;
	lead?: boolean;
	atTheTop?: boolean;
}

interface BarMenu {
	id: string;
	icon: IconName;
	label: string;
	options: SortChoice[];
	value: string;
	onChoose: (next: string) => void;
	preview?: Snippet<[SortChoice]>;
}

interface FiltersOn {
	count: number;
	saved: string | null;
}

export function filterNamed(name: string, on: FiltersOn | null): string {
	if (on === null) return name;
	if (on.saved !== null) return `${name}, saved filter "${on.saved}" on`;
	return `${name}, ${on.count === 1 ? '1 filter' : `${on.count} filters`} on`;
}

export function filtersSaid(on: FiltersOn | null): string {
	if (on === null) return '';
	if (on.saved !== null) return `The saved filter "${on.saved}" is on.`;
	return on.count === 1 ? '1 filter is on.' : `${on.count} filters are on.`;
}

export const FILTERS_PANEL = 'filters';

export const SORT_MENU = 'sort';

export const PHONE_SHEET = 'filter-and-sort';

function isAMenu(id: string | null, tools: ScreenTools): boolean {
	if (id === null) return false;
	if (id === SORT_MENU) return true;
	return (tools.menus ?? []).some((one) => one.id === id);
}

interface ScreenTools {
	query?: Record<string, string>;

	count?: number;

	username?: NarrowedToUsername | null;

	filterable?: Capability;

	subject?: Subject;

	chipVerbs?: (field: string, value: string, label: string) => readonly Verb[];

	fixed?: readonly string[];

	words?: string;

	narrowing?: Narrowing;

	narrowingLead?: Snippet;

	narrowingName?: string;

	menus?: BarMenu[];

	sorts?: readonly SortChoice[] | string;
	sort?: string;
	onSort?: (next: string) => void;

	resizable?: Capability;

	playable?: Capability;

	playing?: boolean;
	onPlay?: () => void;
	playLabel?: string;
	playShortcut?: string;

	extra?: Snippet;

	topExtra?: Snippet;

	besideTheName?: Snippet;

	quiet?: boolean;

	panels?: BarPanel[];
}

const NOTHING: ScreenTools = {};

export const FIELD_FLOOR = 227;

const SEARCH_FIELD = 'form.search';

const MENUS = '.centre > .menus';

const BAR_END = '.actions > *';

const ENDS_KEY = 'sift.screen-bar.ends.1';
const ends = new Map<string, number>(readEnds());

function readEnds(): [string, number][] {
	try {
		const kept: unknown = JSON.parse(localStorage.getItem(ENDS_KEY) ?? '{}');
		if (kept === null || typeof kept !== 'object') return [];
		return Object.entries(kept as Record<string, unknown>).filter(
			(one): one is [string, number] => typeof one[1] === 'number' && Number.isFinite(one[1])
		);
	} catch {
		return [];
	}
}

function widestEnd(): number {
	let most = 0;
	for (const one of ends.values()) most = Math.max(most, one);
	return most;
}

function keepEnd(screen: string, end: number): void {
	if (ends.get(screen) === end) return;
	ends.set(screen, end);
	try {
		localStorage.setItem(ENDS_KEY, JSON.stringify(Object.fromEntries(ends)));
	} catch {}
}

class ScreenBar {
	#tools = $state<ScreenTools>(NOTHING);
	#owner: symbol | null = null;

	open = $state<string | null>(null);

	keptInForce = $state<string | null>(null);

	filtersOn = $state.raw<FiltersOn | null>(null);

	clearAll = $state.raw<(() => void) | null>(null);

	barEnd = $state(0);

	centreFloor = $state(FIELD_FLOOR);

	compact = $state(false);

	tight = $state(false);

	watchRoom(bar: HTMLElement): () => void {
		if (typeof ResizeObserver === 'undefined') return () => {};
		const field = bar.querySelector<HTMLElement>(SEARCH_FIELD);
		const parts = [...bar.querySelectorAll<HTMLElement>(BAR_END)];
		const gapOf = (box: Element | null) =>
			box === null ? 0 : Number.parseFloat(getComputedStyle(box).columnGap) || 0;
		const endWidth = () =>
			Math.ceil(
				parts.reduce((total, one) => total + one.getBoundingClientRect().width, 0) +
					gapOf(parts[0]?.parentElement ?? null) * Math.max(0, parts.length - 1)
			);
		const phone = typeof matchMedia === 'function' ? matchMedia(PHONE_WIDTH) : null;
		const startWidth = () => {
			const toggle = bar.querySelector('.lead button');
			return toggle ? toggle.getBoundingClientRect().width + gapOf(toggle.closest('.lead')) : 0;
		};
		let width = Number.POSITIVE_INFINITY;
		let drawn = 0;
		let full = 0;
		let saved = 0;
		let savedMore = 0;
		const sizes = () => bar.querySelector('.size:not(.off)') !== null;
		let sized = sizes();
		const decide = () => {
			const need = startWidth() + 2 * gapOf(bar) + this.centreFloor + full;
			this.compact = !(phone?.matches ?? false) && width < need;
			this.tight = this.compact && saved > 0 && width < need - saved;
			this.barEnd = Math.max(drawn, this.compact ? 0 : widestEnd());
		};
		const observer = new ResizeObserver((entries) => {
			for (const entry of entries)
				if (entry.target === bar)
					width = entry.contentBoxSize?.[0]?.inlineSize ?? entry.contentRect.width;
			drawn = endWidth();
			if (sizes() !== sized) {
				sized = !sized;
				savedMore = 0;
				if (this.tight) {
					this.tight = false;
					return;
				}
			}
			if (this.tight) savedMore ||= Math.max(0, full - saved - drawn);
			else if (this.compact) saved ||= Math.max(0, full - drawn);
			full = drawn + (this.compact ? saved : 0) + (this.tight ? savedMore : 0);
			const menus = bar.querySelector(MENUS);
			const beside = menus ? menus.getBoundingClientRect().width + gapOf(menus.parentElement) : 0;
			this.centreFloor = Math.ceil(FIELD_FLOOR + beside);
			if (this.#screen !== null && !this.compact) keepEnd(this.#screen, drawn);
			decide();
		});
		this.#screenChanged = decide;
		observer.observe(bar);
		if (field !== null) observer.observe(field);
		for (const one of parts) observer.observe(one);
		phone?.addEventListener('change', decide);
		return () => {
			observer.disconnect();
			this.#screenChanged = null;
			phone?.removeEventListener('change', decide);
		};
	}

	#screenChanged: (() => void) | null = null;

	#screen: string | null = null;

	get tools(): ScreenTools {
		return this.#tools;
	}

	publish(owner: symbol, tools: ScreenTools): void {
		const another = this.#owner !== owner;
		this.#owner = owner;
		this.#tools = tools;
		if (!another) return;
		this.#screen = untrack(() => page.route?.id ?? null);
		this.#screenChanged?.();
	}

	#byHover = false;

	#leaving: ReturnType<typeof setTimeout> | null = null;

	toggle(id: string): void {
		if (this.pin(id)) return;
		this.#cancelLeaving();
		this.#byHover = false;
		this.open = this.open === id ? null : id;
	}

	pin(id: string): boolean {
		if (this.open !== id || !this.#byHover) return false;
		this.#cancelLeaving();
		this.#byHover = false;
		return true;
	}

	show(id: string): void {
		this.#cancelLeaving();
		this.#byHover = false;
		this.open = id;
	}

	showByHover(id: string): void {
		this.#cancelLeaving();
		this.#byHover = true;
		this.open = id;
		this.#watch(true);
	}

	triggers: Element | null = null;

	#pointer: { x: number; y: number } | null = null;
	#watching = false;
	#track = (event: MouseEvent): void => {
		this.#pointer = { x: event.clientX, y: event.clientY };
	};

	#watch(on: boolean): void {
		if (typeof window === 'undefined' || on === this.#watching) return;
		this.#watching = on;
		if (on) window.addEventListener('pointermove', this.#track, { passive: true });
		else window.removeEventListener('pointermove', this.#track);
		if (!on) this.#pointer = null;
	}

	#crossing(): boolean {
		if (this.#pointer === null || typeof document === 'undefined') return false;
		const opened = document.querySelector(
			isAMenu(this.open, this.#tools) ? '[role="listbox"], [role="menu"]' : '.bar-panel'
		);
		return inTheGap(this.#pointer.x, this.#pointer.y, opened, this.triggers);
	}

	stillHere(): void {
		this.#cancelLeaving();
		this.#inside = true;
	}

	shapeHeld = $state(false);
	#drafting = false;
	#inside = false;

	drafting(open: boolean): void {
		this.#drafting = open;
		if (open) this.shapeHeld = true;
		else if (!this.#inside) this.shapeHeld = false;
	}

	#someoneIsTyping(): boolean {
		if (typeof document === 'undefined') return false;
		const active = document.activeElement;
		if (!(active instanceof HTMLElement)) return false;
		if (!active.matches('input, textarea, [contenteditable="true"]')) return false;
		return active.closest('.bar-panel') !== null;
	}

	#aLayerIsOpen(): boolean {
		if (typeof document === 'undefined') return false;
		const layers = '[role="listbox"], [role="menu"], [role="dialog"], [role="alertdialog"]';
		return document.querySelector(layers) !== null;
	}

	#somethingIsUnfinished(): boolean {
		if (typeof document === 'undefined') return false;
		return document.querySelector('.bar-panel [data-unfinished]') !== null;
	}

	leaving(): void {
		this.#inside = false;
		if (!this.#drafting) this.shapeHeld = false;
		if (!this.#byHover || this.open === null) return;
		this.#shutAfterTheGrace();
	}

	#shutAfterTheGrace(): void {
		this.#cancelLeaving();
		this.#leaving = setTimeout(() => {
			this.#leaving = null;
			if (!this.#byHover) return;
			if (this.#crossing()) return this.#shutAfterTheGrace();
			if (!isAMenu(this.open, this.#tools) && this.#aLayerIsOpen()) return;
			if (this.#someoneIsTyping()) return;
			if (this.#somethingIsUnfinished()) return;
			this.close();
		}, LEAVE_MS);
	}

	#cancelLeaving(): void {
		if (this.#leaving === null) return;
		clearTimeout(this.#leaving);
		this.#leaving = null;
	}

	close(): void {
		this.#cancelLeaving();
		this.#watch(false);
		this.#byHover = false;
		this.open = null;
		this.shapeHeld = this.#drafting;
	}

	release(owner: symbol): void {
		if (this.#owner !== owner) return;
		this.#owner = null;
		this.#screen = null;
		this.#tools = NOTHING;
		this.open = null;
	}

	#ownBoxes = $state<symbol[]>([]);

	get ownBox(): boolean {
		return this.#ownBoxes.length > 0;
	}

	claimOwnBox(token: symbol): () => void {
		untrack(() => (this.#ownBoxes = [...this.#ownBoxes, token]));
		return () => {
			untrack(() => (this.#ownBoxes = this.#ownBoxes.filter((one) => one !== token)));
		};
	}
}

export const screenBar = new ScreenBar();
