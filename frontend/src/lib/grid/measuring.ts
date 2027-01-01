// quirk: jsdom lays nothing out, so every box measures zero, and it has no ResizeObserver

export function measuring(card: { width: number; height: number }) {
	const observers: Array<{
		callback: (entries: ResizeObserverEntry[]) => void;
		targets: Set<Element>;
	}> = [];
	const hadObserver = (globalThis as { ResizeObserver?: unknown }).ResizeObserver;
	const hadRect = HTMLElement.prototype.getBoundingClientRect;
	(globalThis as { ResizeObserver?: unknown }).ResizeObserver = class {
		#targets = new Set<Element>();
		constructor(callback: (entries: ResizeObserverEntry[]) => void) {
			observers.push({ callback, targets: this.#targets });
		}
		observe(target: Element) {
			this.#targets.add(target);
		}
		unobserve(target: Element) {
			this.#targets.delete(target);
		}
		disconnect() {
			this.#targets.clear();
		}
	};
	HTMLElement.prototype.getBoundingClientRect = function (this: HTMLElement) {
		const { width, height } = card;
		return {
			width,
			height,
			top: 0,
			left: 0,
			right: width,
			bottom: height,
			x: 0,
			y: 0
		} as DOMRect;
	};
	return {
		deliver() {
			for (const { callback, targets } of observers) {
				callback(
					[...targets].map(
						(target) =>
							({ target, contentRect: target.getBoundingClientRect() }) as ResizeObserverEntry
					)
				);
			}
		},
		done() {
			(globalThis as { ResizeObserver?: unknown }).ResizeObserver = hadObserver;
			HTMLElement.prototype.getBoundingClientRect = hadRect;
		}
	};
}
