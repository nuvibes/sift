import { matches } from '$lib/shell/shortcuts';

import type { Selection } from './selection.svelte';

export const PRESS_HOLD_MS = 300;

export const SLOP = 8;

const HOLDING = 'data-holding';

export const TILE_ID = 'data-tile-id';

export class TileGesture {
	#selection: Selection;
	#order: () => string[];
	#timer: ReturnType<typeof setTimeout> | null = null;
	#held = false;
	#from: { x: number; y: number } | null = null;
	#pressed: HTMLElement | null = null;
	#sweeping = false;
	#sweptTo: string | null = null;
	#runFrom: string | null = null;

	constructor(selection: Selection, order: () => string[]) {
		this.#selection = selection;
		this.#order = order;
	}

	pressStart(id: string, event: PointerEvent): void {
		if (event.button !== 0) return;
		this.#held = false;
		this.#runFrom = null;
		this.pressEnd();

		if (this.#selection.count > 0 && !event.altKey) {
			this.#runFrom = id;
			this.#sweptTo = id;
			this.#startSweeping();
			return;
		}

		this.#from = { x: event.clientX, y: event.clientY };
		this.#pressed = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
		this.#pressed?.setAttribute(HOLDING, '');

		window.addEventListener('pointermove', this.#moved);
		window.addEventListener('scroll', this.#scrolled, { passive: true, capture: true });

		this.#timer = setTimeout(() => {
			this.#selection.only(id);
			this.#held = true;
			this.pressEnd();
			this.#sweptTo = id;
			this.#startSweeping();
		}, PRESS_HOLD_MS);
	}

	#startSweeping(): void {
		this.#sweeping = true;
		window.addEventListener('pointermove', this.#swept);
		window.addEventListener('pointerup', this.#stopSweeping);
		window.addEventListener('pointercancel', this.#stopSweeping);
		window.addEventListener('dragstart', this.#refuseDrag, true);
	}

	pressEnd(): void {
		if (this.#timer) clearTimeout(this.#timer);
		this.#timer = null;
		this.#from = null;
		this.#pressed?.removeAttribute(HOLDING);
		this.#pressed = null;
		window.removeEventListener('pointermove', this.#moved);
		window.removeEventListener('scroll', this.#scrolled, { capture: true });
	}

	#moved = (event: PointerEvent) => {
		if (!this.#from) return;
		const drifted =
			Math.abs(event.clientX - this.#from.x) > SLOP ||
			Math.abs(event.clientY - this.#from.y) > SLOP;
		if (drifted) this.pressEnd();
	};

	#scrolled = () => this.pressEnd();

	#swept = (event: PointerEvent) => {
		if (!this.#sweeping) return;
		const under = document.elementFromPoint(event.clientX, event.clientY);
		const row = under?.closest(`[${TILE_ID}]`);
		const id = row?.getAttribute(TILE_ID);
		if (!id || id === this.#sweptTo) return;
		this.#sweptTo = id;
		if (this.#runFrom !== null) {
			this.#selection.beginRun(this.#runFrom);
			this.#runFrom = null;
			this.#held = true;
		}
		this.#selection.extendTo(id, this.#order());
	};

	#refuseDrag = (event: Event) => {
		event.preventDefault();
		event.stopPropagation();
	};

	#stopSweeping = () => {
		this.#sweeping = false;
		this.#sweptTo = null;
		this.#runFrom = null;
		this.#selection.endRun();
		window.removeEventListener('pointermove', this.#swept);
		window.removeEventListener('pointerup', this.#stopSweeping);
		window.removeEventListener('pointercancel', this.#stopSweeping);
		window.removeEventListener('dragstart', this.#refuseDrag, true);
	};

	get sweeping(): boolean {
		return this.#sweeping;
	}

	selecting(event: MouseEvent | KeyboardEvent): boolean {
		return this.#selection.count > 0 || event.ctrlKey || event.metaKey || event.shiftKey;
	}

	escaped(event?: KeyboardEvent): boolean {
		if (this.#selection.count === 0) return false;
		if (event?.defaultPrevented) return false;
		this.#selection.clear();
		return true;
	}

	undoKeys(event: KeyboardEvent): boolean {
		if (matches(event, 'select.redo')) return this.#selection.redo();
		if (matches(event, 'select.undo')) return this.#selection.undo();
		if (matches(event, 'select.all')) {
			this.#selection.toggleAll(this.#order());
			return true;
		}
		return false;
	}

	handled(id: string, event: MouseEvent | KeyboardEvent): boolean {
		const picking = this.selecting(event);
		this.clicked(id, event);
		return picking;
	}

	clicked(id: string, event: MouseEvent | KeyboardEvent): void {
		if (this.#held) {
			this.#held = false;
			event.preventDefault();
			event.stopPropagation();
			return;
		}
		if (!this.selecting(event)) return;
		event.preventDefault();
		event.stopPropagation();
		this.#selection.pick(id, event, this.#order());
	}
}
