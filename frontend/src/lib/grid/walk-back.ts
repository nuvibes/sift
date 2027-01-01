import type { PageStart } from './grid.svelte';

interface Pages {
	items: readonly { id: string }[];
	offset: number;
	nextOffset: number;
	containerWidth: number;
	rowHeight: number;
	rowsPerScreen: number;
}

export class WalkBack {
	#left: { from: string; near: number }[] = [];
	#size = '';

	next(pages: Pages): PageStart {
		const first = pages.items[0]?.id;
		if (first === undefined || this.#sizeOf(pages) !== this.#size) this.forget();
		this.#size = this.#sizeOf(pages);
		if (first !== undefined) this.#left.push({ from: first, near: pages.offset });
		return { at: pages.nextOffset };
	}

	previous(pages: Pages, anchored: boolean): PageStart {
		const page = this.#sizeOf(pages) === this.#size ? this.#left.pop() : undefined;
		if (page === undefined) return { endingAt: pages.offset };
		if (page.near === 0) return { at: 0 };
		return anchored ? page : { at: page.near };
	}

	forget(): void {
		this.#left = [];
	}

	#sizeOf(pages: Pages): string {
		return `${pages.containerWidth}x${pages.rowHeight}x${pages.rowsPerScreen}`;
	}
}
