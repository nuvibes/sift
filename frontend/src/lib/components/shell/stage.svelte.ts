import { aboutToChange } from '$lib/components/player/motion';

const IDLE_MS = 2500;

export const EDGE_BAND = 96;

class Stage {
	#element: HTMLElement | null = null;

	filling = $state(false);

	barHidden = $state(false);

	driven = $state(false);

	#idle: ReturnType<typeof setTimeout> | null = null;
	#canHover = false;

	register(element: HTMLElement | null): void {
		this.#element = element;
	}

	get whatFillsTheWindow(): HTMLElement | null {
		return this.filling ? this.#element : null;
	}

	watch(): () => void {
		this.#canHover = window.matchMedia?.('(hover: hover)')?.matches ?? false;
		const changed = () => {
			this.filling = this.#element !== null && document.fullscreenElement === this.#element;
			if (!this.filling) {
				this.barHidden = false;
				this.#stopClock();
				return;
			}
			this.wake();
		};
		const moved = () => this.wake();
		document.addEventListener('fullscreenchange', changed);
		document.addEventListener('pointermove', moved);
		document.addEventListener('keydown', moved);
		changed();
		return () => {
			document.removeEventListener('fullscreenchange', changed);
			document.removeEventListener('pointermove', moved);
			document.removeEventListener('keydown', moved);
			this.#stopClock();
		};
	}

	toggle(): void {
		if (document.fullscreenElement) {
			void document.exitFullscreen?.();
			return;
		}
		aboutToChange();
		void this.#element?.requestFullscreen?.();
	}

	toggleBar(): void {
		if (!this.filling) return;
		if (this.driven) return;
		this.barHidden = !this.barHidden;
		if (this.barHidden) this.#stopClock();
		else this.wake();
	}

	wake(): void {
		if (!this.filling) return;
		if (this.driven) return;
		this.barHidden = false;
		this.#stopClock();
		if (!this.#canHover) return;
		this.#idle = setTimeout(() => (this.barHidden = true), IDLE_MS);
	}

	#stopClock(): void {
		if (this.#idle) clearTimeout(this.#idle);
		this.#idle = null;
	}
}

export const stage = new Stage();

export function drawnWhileFilled(node: HTMLElement): (() => void) | undefined {
	const box = stage.whatFillsTheWindow;
	if (box === null || box.contains(node)) return undefined;
	const place = document.createComment('drawn while filled');
	node.before(place);
	box.append(node);
	return () => {
		place.replaceWith(node);
	};
}
