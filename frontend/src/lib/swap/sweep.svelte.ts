// SPDX-License-Identifier: AGPL-3.0-or-later

import { Selection } from '$lib/components/common/selection.svelte';
import { TILE_ID, TileGesture } from '$lib/components/common/tile-gesture.svelte';
import { swapMode, type SwapKind, type SwapPick } from './mode.svelte';

export interface SwapRow {
	id: string;
	file: string;
	name: string;
	concealed: boolean;
	refused?: boolean;
	kind?: SwapKind;
}

export class SwapSelection extends Selection {
	#rows: () => readonly SwapRow[];

	constructor(rows: () => readonly SwapRow[]) {
		super();
		this.#rows = rows;
	}

	takeUp(): void {
		this.hold(
			this.#rows()
				.filter((row) => swapMode.has(row.kind ?? 'asset', row.file))
				.map((row) => row.id)
		);
	}

	only(id: string): void {
		super.only(id);
		this.#mirror();
	}

	extendTo(id: string, items: readonly string[]): void {
		super.extendTo(id, items);
		this.#mirror();
	}

	toggle(id: string): void {
		super.toggle(id);
		this.#mirror();
	}

	toggleAll(items: readonly string[]): void {
		super.toggleAll(items);
		this.#mirror();
	}

	undo(): boolean {
		const moved = super.undo();
		if (moved) this.#mirror();
		return moved;
	}

	redo(): boolean {
		const moved = super.redo();
		if (moved) this.#mirror();
		return moved;
	}

	adopt(ids: readonly string[]): SwapPick[] {
		this.takeUp();
		this.hold([...this.ids, ...ids]);
		return this.#mirror();
	}

	#mirror(): SwapPick[] {
		const wanted = new Map<string, SwapRow & { picked: boolean }>();
		for (const row of this.#rows()) {
			if (row.concealed || row.refused) continue;
			const key = `${row.kind ?? 'asset'}:${row.file}`;
			const seen = wanted.get(key);
			const picked = this.has(row.id) || (seen?.picked ?? false);
			wanted.set(key, { ...row, picked });
		}
		const taken: SwapPick[] = [];
		const dropped: { kind: SwapKind; id: string }[] = [];
		for (const row of wanted.values()) {
			const kind = row.kind ?? 'asset';
			const held = swapMode.has(kind, row.file);
			if (row.picked && !held) taken.push({ kind, id: row.file, name: row.name });
			else if (!row.picked && held) dropped.push({ kind, id: row.file });
		}
		swapMode.dropMany(dropped);
		return swapMode.takeMany(taken);
	}
}

export const SWAP_KIND = 'data-swap-kind';
export const SWAP_ID = 'data-swap-id';
export const SWAP_NAME = 'data-swap-name';
export const SWAP_REFUSED = 'data-swap-refused';

function cardsOnPage(): SwapRow[] {
	if (typeof document === 'undefined') return [];
	return [...document.querySelectorAll<HTMLElement>(`[${TILE_ID}][${SWAP_KIND}]`)].map((card) => ({
		id: card.getAttribute(TILE_ID) ?? '',
		file: card.getAttribute(SWAP_ID) ?? '',
		name: card.getAttribute(SWAP_NAME) ?? '',
		kind: card.getAttribute(SWAP_KIND) as SwapKind,
		concealed: false,
		refused: card.hasAttribute(SWAP_REFUSED)
	}));
}

class CardSweep {
	#picks = new SwapSelection(cardsOnPage);
	#gesture = new TileGesture(this.#picks, () => cardsOnPage().map((row) => row.id));

	pressStart(id: string, event: PointerEvent): void {
		this.#picks.takeUp();
		this.#gesture.pressStart(id, event);
	}

	pressEnd(): void {
		this.#gesture.pressEnd();
	}

	clicked(id: string, event: MouseEvent): boolean {
		this.#gesture.clicked(id, event);
		return event.defaultPrevented;
	}
}

export const cardSweep = new CardSweep();
