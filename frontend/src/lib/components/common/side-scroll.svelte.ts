import { nudgeDelay } from './scroll-nudge';

const AT_THE_END = 0.5;

export class SideScroll {
	#box = $state<HTMLElement | null>(null);
	canBack = $state(false);
	canOn = $state(false);

	#held: ReturnType<typeof setTimeout> | null = null;

	readonly take = (element: HTMLElement | null): void => {
		this.#box = element;
	};

	measure(): void {
		const box = this.#box;
		if (box === null) return;
		this.canBack = box.scrollLeft > AT_THE_END;
		this.canOn = box.scrollLeft < box.scrollWidth - box.clientWidth - AT_THE_END;
	}

	#oneItem(box: HTMLElement): number {
		const first = box.querySelector<HTMLElement>('li');
		return first?.offsetWidth ?? box.clientWidth;
	}

	readonly stop = (): void => {
		if (this.#held !== null) clearTimeout(this.#held);
		this.#held = null;
	};

	readonly nudge = (way: -1 | 1): void => {
		this.stop();
		let tick = 0;
		const step = () => {
			const box = this.#box;
			if (box === null) return;
			box.scrollLeft += way * this.#oneItem(box);
			this.measure();
			if (way < 0 ? !this.canBack : !this.canOn) return;
			this.#held = setTimeout(step, nudgeDelay(tick++));
		};
		step();
	};

	watch(): (() => void) | undefined {
		const box = this.#box;
		if (box === null) return undefined;
		this.measure();
		const again = () => this.measure();
		box.addEventListener('scroll', again, { passive: true });
		const watching = new ResizeObserver(again);
		watching.observe(box);
		const inside = box.firstElementChild;
		if (inside !== null) watching.observe(inside);
		return () => {
			box.removeEventListener('scroll', again);
			watching.disconnect();
			this.stop();
		};
	}
}
