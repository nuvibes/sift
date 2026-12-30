/*
 * Which tiles of a wall are mounted: those near what its scrolling box shows (`tilesNear`). A page
 * is several screenfuls, and a new order or a new question would otherwise build and throw away
 * every tile of all of them.
 */
import { tick, untrack } from 'svelte';
import { tilesNear, viewInSteps, type Wall, type WallView } from './justify';

/* What an element says as it loses the focus. */
const LEAVING = ['blur', 'focusout'] as const;

export class WallWindow {
	/** The box the tiles are placed in, whose top is where the wall's coordinates begin. */
	box = $state<HTMLElement | null>(null);
	#scroller: HTMLElement | null = null;
	#view = $state<WallView>({ top: 0, height: 0 });
	#wall: () => Wall;
	/** What has the focus in the wall, while its tiles are being laid. */
	#moving: HTMLElement | null = null;

	readonly near = $derived.by(() => tilesNear(this.#wall().tiles, this.#view));

	/** What the box showed at the last look, in whole quarters of a screenful. */
	get view(): WallView {
		return this.#view;
	}

	get height(): number {
		return this.#scroller?.clientHeight ?? 0;
	}

	/* From the layout rather than the drawn boxes: a page easing in is drawn a little lower. */
	#wallTop(): number {
		const down = (element: HTMLElement | null): number =>
			element ? element.offsetTop + down(element.offsetParent as HTMLElement | null) : 0;
		return down(this.box) - down(this.#scroller);
	}

	/** Where the top of the screen is in the wall, to the pixel; less than nothing over it. */
	get top(): number {
		return (this.#scroller?.scrollTop ?? 0) - this.#wallTop();
	}

	scrollTo(y: number): void {
		if (this.#scroller) this.#scroller.scrollTop = this.#wallTop() + y;
	}

	/** The screen's own top, over the wall. */
	toStart(): void {
		if (this.#scroller) this.#scroller.scrollTop = 0;
	}

	/** The rows on screen now stand this much further down: they stay where they are seen, and
	 *  their tiles stay mounted. */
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
		/* The wall's box arrives after the frame's: measured again once it is there. */
		$effect(() => {
			if (this.box) this.look();
		});
		/* Before the tiles are laid again, and once they are. */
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

	/* A browser takes the focus off an element as it is moved, and says so there and then, with the
	 * list half laid. A tile answering that reads its own row from inside the list's update, which
	 * leaves the list following nothing: no later page is drawn. A tile moved has not been left, so
	 * nobody is told, and it has the focus again once the tiles are down. */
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

	/** Read what the box shows now. UNTRACKED: the attachment that follows the box calls this, and
	 *  reading the view there would attach it again at every quarter screen, so the listeners after
	 *  this one would miss that scroll. */
	look = (): void => untrack(() => this.#read());

	#read(): void {
		const scroller = this.#scroller;
		if (!scroller || !this.box) return;
		const top = scroller.getBoundingClientRect().top - this.box.getBoundingClientRect().top;
		const next = viewInSteps(top, scroller.clientHeight);
		if (next.top !== this.#view.top || next.height !== this.#view.height) this.#view = next;
	}

	/** Follow the scrolling box; the answer stops following it. Synchronous, so the tiles
	 *  scrolled to are mounted before the frame is painted. */
	listen(scroller: HTMLElement): () => void {
		this.#scroller = scroller;
		this.look();
		scroller.addEventListener('scroll', this.look, { passive: true });
		return () => scroller.removeEventListener('scroll', this.look);
	}
}
