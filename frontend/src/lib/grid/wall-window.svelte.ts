import { tick, untrack } from 'svelte';
import { tilesNear, viewInSteps, type Wall, type WallView } from './justify';

const LEAVING = ['blur', 'focusout'] as const;

export class WallWindow {
	box = $state<HTMLElement | null>(null);
	#scroller: HTMLElement | null = null;
	#view = $state<WallView>({ top: 0, height: 0 });
	#wall: () => Wall;
	#moving: HTMLElement | null = null;

	readonly near = $derived.by(() => tilesNear(this.#wall().tiles, this.#view));

	get view(): WallView {
		return this.#view;
	}

	get height(): number {
		return this.#scroller?.clientHeight ?? 0;
	}

	#wallTop(): number {
		const down = (element: HTMLElement | null): number =>
			element ? element.offsetTop + down(element.offsetParent as HTMLElement | null) : 0;
		return down(this.box) - down(this.#scroller);
	}

	get top(): number {
		return (this.#scroller?.scrollTop ?? 0) - this.#wallTop();
	}

	scrollTo(y: number): void {
		if (this.#scroller) this.#scroller.scrollTop = this.#wallTop() + y;
	}

	toStart(): void {
		if (this.#scroller) this.#scroller.scrollTop = 0;
	}

	follow(by: number): void {
		if (by === 0) return;
		this.#view = { ...this.#view, top: this.#view.top + by };
		void tick().then(() => {
			this.scrollTo(this.top + by);
			this.look();
		});
	}

	constructor(wall: () => Wall) {
		this.#wall = wall;
		$effect(() => {
			if (this.box) this.look();
		});
		$effect.pre(() => {
			void this.near;
			const at = document.activeElement;
			const within = untrack(() => this.box)?.contains(at);
			this.#moving = within && at instanceof HTMLElement ? at : null;
		});
		$effect(() => {
			void this.near;
			this.#laid();
		});
		$effect(() => {
			const box = this.box;
			if (!box) return;
			for (const type of LEAVING) box.addEventListener(type, this.#stay, true);
			return () => {
				for (const type of LEAVING) box.removeEventListener(type, this.#stay, true);
			};
		});
	}

	// quirk: A browser takes the focus off an element as it is moved, and fires focusout in the middle of the move
	#stay = (event: FocusEvent): void => {
		if (this.#moving !== null && event.target === this.#moving && event.relatedTarget === null)
			event.stopImmediatePropagation();
	};

	#laid(): void {
		const moved = this.#moving;
		this.#moving = null;
		if (moved?.isConnected && document.activeElement === document.body)
			moved.focus({ preventScroll: true });
	}

	look = (): void => untrack(() => this.#read());

	#read(): void {
		const scroller = this.#scroller;
		if (!scroller || !this.box) return;
		const top = scroller.getBoundingClientRect().top - this.box.getBoundingClientRect().top;
		const next = viewInSteps(top, scroller.clientHeight);
		if (next.top !== this.#view.top || next.height !== this.#view.height) this.#view = next;
	}

	listen(scroller: HTMLElement): () => void {
		this.#scroller = scroller;
		this.look();
		scroller.addEventListener('scroll', this.look, { passive: true });
		return () => scroller.removeEventListener('scroll', this.look);
	}
}
