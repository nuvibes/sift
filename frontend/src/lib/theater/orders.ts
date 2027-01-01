import {
	RANDOM,
	RELEVANCE,
	RESHUFFLE,
	RESHUFFLE_OPTION,
	SIMILARITY,
	similarityChoice,
	similarToQuery,
	SORT_OPTIONS,
	WALL_ONLY_ORDERS
} from '$lib/grid/sort-state.svelte';
import type { SortChoice } from '$lib/components/shell/screen-bar.svelte';

const NOT_IN_A_CELL: ReadonlySet<string> = new Set([RELEVANCE, ...WALL_ONLY_ORDERS]);

export const CELL_ORDERS: readonly { value: string; label: string }[] = SORT_OPTIONS.filter(
	(option) => !NOT_IN_A_CELL.has(option.value)
).map((option) => ({ value: option.value, label: option.label }));

export const CELL_DEFAULT_ORDER = 'newest';

export function cellOrders(sort: string | null, source = ''): readonly SortChoice[] {
	const rows = CELL_ORDERS.map((row) =>
		row.value === SIMILARITY ? similarityChoice(similarToQuery(source), row.label) : row
	);
	return sort === RANDOM ? [...rows, RESHUFFLE_OPTION] : rows;
}

export function orderPressed(next: string): string {
	return next === RESHUFFLE ? RANDOM : next;
}

export const NO_CELL_TO_ORDER = 'Choose a cell to change its order';

export interface Orderable {
	orderBy(next: string | null): void;
	reorder(): Promise<void>;
	restart(): Promise<void>;
}

export function applyOrder(cells: Iterable<Orderable>, next: string): void {
	const order = orderPressed(next);
	for (const cell of cells) {
		cell.orderBy(order);
		void (order === RANDOM ? cell.restart() : cell.reorder());
	}
}

export function pressShuffle(cells: Iterable<Orderable>, shuffling: boolean): void {
	for (const cell of cells) {
		cell.orderBy(shuffling ? null : RANDOM);
		void cell.reorder();
	}
}

export function anotherRound<T extends { id: string }>(
	before: readonly string[],
	fresh: readonly T[],
	ended: string | null,
	passed: ReadonlySet<string> = new Set(),
	showing: (ids: readonly string[]) => readonly string[] = (ids) => ids
): T[] {
	const played = before.filter((id) => !passed.has(id));
	const playable = fresh.filter((file) => !passed.has(file.id));
	const gone = fresh.filter((file) => passed.has(file.id));
	if (playable.length < 2) return [...fresh];
	const shown = (run: readonly T[]) => showing(run.map((file) => file.id));
	const same = (run: readonly T[]) => {
		const order = shown(run);
		return order.length === played.length && order.every((id, at) => id === played[at]);
	};
	const opensOnEnded = (run: readonly T[]) => shown(run)[0] === ended;
	const turned = [...playable].reverse();
	const rotated = (run: readonly T[]) => [...run.slice(1), run[0]];
	const choices = [[...playable], turned, rotated(playable), rotated(turned)];
	const chosen =
		choices.find((run) => !same(run) && !opensOnEnded(run)) ??
		choices.find((run) => !opensOnEnded(run)) ??
		choices.find((run) => !same(run)) ??
		playable;
	return [...chosen, ...gone];
}

export function showingOrder(
	ids: readonly string[],
	direct: (id: string) => boolean,
	tries: number,
	avoid: string | null = null
): string[] {
	const left = [...ids];
	const shown: string[] = [];
	let last = avoid;
	while (left.length > 0) {
		const open = left.filter((id) => id !== last);
		const within = (open.length > 0 ? open : left).slice(0, Math.max(1, tries));
		const pick = within.find(direct) ?? within[0];
		left.splice(left.indexOf(pick), 1);
		shown.push(pick);
		last = pick;
	}
	return shown;
}
