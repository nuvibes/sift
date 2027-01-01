import { api } from '$lib/api/client';
import { DESK_WIDTH } from '$lib/components/common/phone-width.svelte';
import { settingChanges } from '$lib/library/changes.svelte';
import { clearStored, readStored, writeStored } from '$lib/shell/remembered.svelte';

import { DEFAULT_RAIL_ORDER, navItem, RAIL_DIVIDER } from './nav';
import type { components } from '$lib/api/schema';

export type RailRegion = 'above' | 'middle' | 'below';

const COLLAPSED_KEY = 'sift.rail.collapsed';
const ORDER_KEY = 'sift.rail.order';
const HIDDEN_KEY = 'sift.rail.hidden';
const ACCOUNT_KEY = 'sift.rail.account';

const REMOTE_ORDER = 'rail.order';
const REMOTE_HIDDEN = 'rail.hidden';

const NO_ROOM_FOR_LABELS = `${DESK_WIDTH} and (max-width: 1023px)`;

function read(key: string): string | null {
	return readStored(key);
}

function write(key: string, value: string | null): void {
	if (value === null) clearStored(key);
	else writeStored(key, value);
}

function listed(value: string | null): string[] {
	return (value ?? '')
		.split(',')
		.map((part) => part.trim())
		.filter((part) => part.length > 0);
}

function readList(key: string): string[] {
	return listed(read(key));
}

const RENAMED: Readonly<Record<string, string>> = {
	platforms: 'sites'
};

function arrange(stored: string[]): string[] {
	const known = new Set(DEFAULT_RAIL_ORDER);
	const seen = new Set<string>();
	const order: string[] = [];

	for (const was of stored) {
		const id = RENAMED[was] ?? was;
		if (!known.has(id) || seen.has(id)) continue;
		seen.add(id);
		order.push(id);
	}

	for (const id of DEFAULT_RAIL_ORDER) {
		if (seen.has(id)) continue;

		let at = 0;
		for (let step = DEFAULT_RAIL_ORDER.indexOf(id) - 1; step >= 0; step -= 1) {
			const above = order.indexOf(DEFAULT_RAIL_ORDER[step]);
			if (above !== -1) {
				at = above + 1;
				break;
			}
		}
		order.splice(at, 0, id);
		seen.add(id);
	}

	return order;
}

function hideable(id: string): boolean {
	const item = navItem(id);
	return item !== undefined && !item.fixed;
}

class RailState {
	collapsed = $state(read(COLLAPSED_KEY) === '1');

	order = $state<string[]>(arrange(readList(ORDER_KEY)));

	hidden = $state<string[]>(readList(HIDDEN_KEY).filter(hideable));

	editing = $state(false);

	narrow = $state(false);

	#hydrated = false;

	#arrangedEarly = false;

	constructor() {
		if (typeof matchMedia !== 'function') return;
		const query = matchMedia(NO_ROOM_FOR_LABELS);
		this.narrow = query.matches;
		query.addEventListener('change', (event) => (this.narrow = event.matches));
	}

	async hydrate(accountId: string): Promise<void> {
		const owner = read(ACCOUNT_KEY);
		if (owner !== null && owner !== accountId) {
			this.order = arrange([]);
			this.hidden = [];
			write(ORDER_KEY, null);
			write(HIDDEN_KEY, null);
		}
		write(ACCOUNT_KEY, accountId);

		let carryUp = false;

		try {
			const answer = await api.get<components['schemas']['InterfaceState']>('/settings/interface');
			const order = answer.state[REMOTE_ORDER] ?? null;
			const hidden = answer.state[REMOTE_HIDDEN] ?? null;

			if (this.#arrangedEarly) {
				carryUp = true;
			} else {
				this.order = arrange(listed(order));
				this.hidden = listed(hidden).filter(hideable);
				write(ORDER_KEY, order);
				write(HIDDEN_KEY, hidden);
			}
		} catch {
		} finally {
			this.#hydrated = true;
			this.#arrangedEarly = false;
			if (carryUp) this.#remember();
		}
	}

	release(): void {
		this.#hydrated = false;
		this.#arrangedEarly = false;
	}

	#remember(): void {
		const arranged = this.order.join(',');
		const order = arranged === DEFAULT_RAIL_ORDER.join(',') ? '' : arranged;
		const hidden = this.hidden.join(',');
		write(ORDER_KEY, order || null);
		write(HIDDEN_KEY, hidden || null);

		if (!this.#hydrated) {
			this.#arrangedEarly = true;
			return;
		}
		this.#writing += 1;
		void api
			.put('/settings/interface', {
				body: { state: { [REMOTE_ORDER]: order || null, [REMOTE_HIDDEN]: hidden || null } }
			})
			.catch(() => {})
			.finally(() => (this.#writing -= 1));
	}

	#writing = 0;

	async follow(): Promise<void> {
		if (!this.#hydrated || this.#writing > 0) return;
		try {
			const answer = await api.get<components['schemas']['InterfaceState']>('/settings/interface');
			if (this.#writing > 0) return;
			const order = answer.state[REMOTE_ORDER] ?? null;
			const hidden = answer.state[REMOTE_HIDDEN] ?? null;
			this.order = arrange(listed(order));
			this.hidden = listed(hidden).filter(hideable);
			write(ORDER_KEY, order);
			write(HIDDEN_KEY, hidden);
		} catch {}
	}

	get iconsOnly(): boolean {
		return this.collapsed || this.narrow;
	}

	toggle(): void {
		this.collapsed = !this.collapsed;
		write(COLLAPSED_KEY, this.collapsed ? '1' : null);
	}

	shows(id: string): boolean {
		return !this.hidden.includes(id);
	}

	hide(id: string): void {
		if (!hideable(id) || this.hidden.includes(id)) return;
		this.hidden = [...this.hidden, id];
		this.#remember();
	}

	show(id: string): void {
		if (!this.hidden.includes(id)) return;
		this.hidden = this.hidden.filter((each) => each !== id);
		this.#remember();
	}

	#place(rest: string[], id: string, to: number): void {
		const next = [...rest];
		next.splice(Math.max(0, Math.min(to, next.length)), 0, id);
		if (next.length === this.order.length && next.every((each, at) => each === this.order[at])) {
			return;
		}

		this.order = next;
		this.#remember();
	}

	wouldMove(id: string, reference: string, side: 'before' | 'after'): boolean {
		if (id === RAIL_DIVIDER || id === reference) return false;
		const from = this.order.indexOf(id);
		if (from === -1) return false;

		const rest = this.order.filter((each) => each !== id);
		const at = rest.indexOf(reference);
		if (at === -1) return false;

		return (side === 'after' ? at + 1 : at) !== from;
	}

	placeBy(id: string, reference: string, side: 'before' | 'after'): void {
		if (id === RAIL_DIVIDER || id === reference) return;
		if (!this.order.includes(id)) return;

		const rest = this.order.filter((each) => each !== id);
		const at = rest.indexOf(reference);
		if (at === -1) return;

		this.#place(rest, id, side === 'after' ? at + 1 : at);
	}

	placeInRegion(id: string, region: RailRegion): void {
		if (id === RAIL_DIVIDER || !this.order.includes(id)) return;

		const rest = this.order.filter((each) => each !== id);
		const divider = rest.indexOf(RAIL_DIVIDER);
		const to =
			divider === -1
				? rest.length
				: region === 'above'
					? divider
					: region === 'middle'
						? divider + 1
						: rest.length;

		this.#place(rest, id, to);
	}

	nudge(id: string, direction: -1 | 1): void {
		const drawn = this.order.filter((each) => each === RAIL_DIVIDER || this.shows(each));
		const at = drawn.indexOf(id);
		if (at === -1) return;

		const landing = drawn[at + direction];
		if (landing === undefined) return;

		this.placeBy(id, landing, direction === 1 ? 'after' : 'before');
	}

	reset(): void {
		this.order = [...DEFAULT_RAIL_ORDER];
		this.hidden = [];
		this.#remember();
	}

	#before: { order: string[]; hidden: string[] } | null = null;

	hold(): void {
		this.#before = { order: [...this.order], hidden: [...this.hidden] };
	}

	revert(): void {
		if (this.#before === null) return;
		this.order = [...this.#before.order];
		this.hidden = [...this.#before.hidden];
		this.#before = null;
		this.#remember();
	}

	settle(): void {
		this.#before = null;
	}
}

export const rail = new RailState();

settingChanges.subscribe(() => void rail.follow());
