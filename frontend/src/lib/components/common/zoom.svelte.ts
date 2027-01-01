const MAX_ZOOM = 8;

const STEP = MAX_ZOOM / 4;

const A_PRESS_NOT_A_DRAG = 4;

const GLIDE_MS = 320;

const TAP_ZOOM = 2.5;

const NEARLY_FIT = 1.1;

interface Point {
	x: number;
	y: number;
}

interface Fit {
	middle: Point;
	room: { width: number; height: number };
	shown: { width: number; height: number };
}

interface Hold {
	middle: Point;
	spread: number | null;
	zoom: number;
	panX: number;
	panY: number;
}

interface Grab {
	x: number;
	y: number;
	panX: number;
	panY: number;
}

export class Zoomable {
	zoom = $state(1);
	panX = $state(0);
	panY = $state(0);

	canMagnify = $state(false);

	#element: HTMLElement | null = null;
	#beforeStep: { zoom: number; panX: number; panY: number } | null = null;
	#grabbed = $state<Grab | null>(null);
	#panned = false;
	#glideTimer: ReturnType<typeof setTimeout> | null = null;
	readonly #fingers = new Map<number, Point>();
	#hold: Hold | null = null;

	gliding = $state(false);

	get magnified(): boolean {
		return this.zoom !== 1;
	}

	get dragging(): boolean {
		return this.#grabbed !== null;
	}

	get cursor(): 'zoom-in' | 'zoom-out' | 'grab' | 'grabbing' | null {
		if (this.dragging) return 'grabbing';
		if (this.canMagnify) return this.magnified ? 'zoom-out' : 'zoom-in';
		return this.magnified ? 'grab' : null;
	}

	get scale(): string | null {
		return this.magnified ? String(this.zoom) : null;
	}

	get offset(): string | null {
		return this.magnified ? `${this.panX}px ${this.panY}px` : null;
	}

	watch(element: HTMLElement | null): void {
		this.#element = element;
	}

	get transition(): string | null {
		return this.gliding
			? 'scale var(--dur-slow) var(--ease), translate var(--dur-slow) var(--ease)'
			: null;
	}

	get panned(): boolean {
		return this.#panned;
	}

	step(event: { clientX: number; clientY: number }): boolean {
		if (!this.#element) return false;
		this.#beforeStep = { zoom: this.zoom, panX: this.panX, panY: this.panY };

		if (this.magnified) {
			this.zoom = 1;
			this.panX = 0;
			this.panY = 0;
			this.#glide();
			return true;
		}

		this.#about(event.clientX, event.clientY, STEP / this.zoom);
		this.zoom = STEP;
		this.#clamp();
		this.#glide();
		return true;
	}

	undoStep(): boolean {
		if (!this.#beforeStep) return false;
		const { zoom, panX, panY } = this.#beforeStep;
		this.#beforeStep = null;
		this.zoom = zoom;
		this.panX = panX;
		this.panY = panY;
		this.#stopGliding();
		return true;
	}

	#about(x: number, y: number, growth: number): void {
		if (!this.#element) return;
		const box = this.#element.getBoundingClientRect();
		const fromMiddleX = x - (box.left + box.width / 2);
		const fromMiddleY = y - (box.top + box.height / 2);
		this.panX = this.panX + fromMiddleX - fromMiddleX * growth;
		this.panY = this.panY + fromMiddleY - fromMiddleY * growth;
	}

	#glide(): void {
		if (this.#glideTimer) clearTimeout(this.#glideTimer);
		this.gliding = true;
		this.#glideTimer = setTimeout(() => {
			this.gliding = false;
			this.#glideTimer = null;
		}, GLIDE_MS);
	}

	#stopGliding(): void {
		if (this.#glideTimer) clearTimeout(this.#glideTimer);
		this.#glideTimer = null;
		this.gliding = false;
	}

	reset(): void {
		this.zoom = 1;
		this.panX = 0;
		this.panY = 0;
		this.#grabbed = null;
		this.#panned = false;
		this.#beforeStep = null;
		this.#fingers.clear();
		this.#hold = null;
		this.#stopGliding();
	}

	#limit(): { x: number; y: number } | null {
		if (!this.#element) return null;
		const box = this.#element.getBoundingClientRect();
		if (box.width === 0 || box.height === 0) return null;
		const width = box.width / this.zoom;
		const height = box.height / this.zoom;
		return { x: (width * this.zoom - width) / 2, y: (height * this.zoom - height) / 2 };
	}

	#clamp(): void {
		const bound = this.#limit();
		if (!bound) return;
		this.panX = Math.min(bound.x, Math.max(-bound.x, this.panX));
		this.panY = Math.min(bound.y, Math.max(-bound.y, this.panY));
	}

	wheel(event: WheelEvent): boolean {
		if (!this.#element) return false;
		event.preventDefault();
		const next = Math.min(MAX_ZOOM, Math.max(1, this.zoom * Math.exp(-event.deltaY / 500)));
		if (next === this.zoom) return false;
		this.#stopGliding();
		this.#beforeStep = null;

		const box = this.#element.getBoundingClientRect();
		const fromMiddleX = event.clientX - (box.left + box.width / 2);
		const fromMiddleY = event.clientY - (box.top + box.height / 2);
		const growth = next / this.zoom;

		this.panX = this.panX + fromMiddleX - fromMiddleX * growth;
		this.panY = this.panY + fromMiddleY - fromMiddleY * growth;
		this.zoom = next;

		this.#clamp();
		return true;
	}

	grab(event: PointerEvent): void {
		if (event.button !== 0) return;
		this.#panned = false;
		if (!this.magnified) return;
		event.preventDefault();
		this.#stopGliding();
		this.#grabbed = { x: event.clientX, y: event.clientY, panX: this.panX, panY: this.panY };
		if (event.currentTarget instanceof HTMLElement) {
			event.currentTarget.setPointerCapture?.(event.pointerId);
		}
	}

	drag(event: PointerEvent): void {
		if (!this.#grabbed) return;
		const travelled =
			Math.abs(event.clientX - this.#grabbed.x) + Math.abs(event.clientY - this.#grabbed.y);
		if (travelled > A_PRESS_NOT_A_DRAG) {
			this.#panned = true;
			this.#beforeStep = null;
		}
		this.panX = this.#grabbed.panX + (event.clientX - this.#grabbed.x);
		this.panY = this.#grabbed.panY + (event.clientY - this.#grabbed.y);
		this.#clamp();
	}

	release(event: PointerEvent): boolean {
		if (!this.#grabbed) return false;
		this.#grabbed = null;
		if (event.currentTarget instanceof HTMLElement) {
			event.currentTarget.releasePointerCapture?.(event.pointerId);
		}
		return true;
	}

	touch(event: PointerEvent): void {
		this.#fingers.set(event.pointerId, { x: event.clientX, y: event.clientY });
		this.#takeHold();
	}

	touchMove(event: PointerEvent): void {
		if (!this.#fingers.has(event.pointerId)) return;
		this.#fingers.set(event.pointerId, { x: event.clientX, y: event.clientY });
		const [now, from, fit] = [this.#held(), this.#hold, this.#fit()];
		if (now === null || from === null || fit === null) return;
		if (now.spread === null && !this.magnified) return;
		this.#stopGliding();
		const growth = now.spread === null || !from.spread ? 1 : now.spread / from.spread;
		this.#place(fit, from, from.zoom * growth, now.middle);
	}

	touchEnd(event: PointerEvent): void {
		if (!this.#fingers.delete(event.pointerId)) return;
		this.#takeHold();
		if (this.#fingers.size === 0 && this.magnified && this.zoom < NEARLY_FIT) this.#home();
	}

	doubleTap({ clientX: x, clientY: y }: { clientX: number; clientY: number }): void {
		if (this.magnified) return this.#home();
		const fit = this.#fit();
		if (fit === null) return;
		const from = { middle: { x, y }, zoom: 1, panX: 0, panY: 0 };
		this.#place(fit, from, TAP_ZOOM, from.middle);
		this.#glide();
	}

	#home(): void {
		this.zoom = 1;
		this.panX = 0;
		this.panY = 0;
		this.#glide();
	}

	#takeHold(): void {
		this.#hold = this.#held();
	}

	#held(): Hold | null {
		const [first, second] = this.#fingers.values();
		if (!first) return null;
		const stood = { zoom: this.zoom, panX: this.panX, panY: this.panY };
		if (!second) return { middle: first, spread: null, ...stood };
		return {
			middle: { x: (first.x + second.x) / 2, y: (first.y + second.y) / 2 },
			spread: Math.hypot(first.x - second.x, first.y - second.y),
			...stood
		};
	}

	#place(fit: Fit, from: Omit<Hold, 'spread'>, zoom: number, to: Point): void {
		this.zoom = Math.min(MAX_ZOOM, Math.max(1, zoom));
		const growth = this.zoom / from.zoom;
		const x = to.x - fit.middle.x - (from.middle.x - fit.middle.x - from.panX) * growth;
		const y = to.y - fit.middle.y - (from.middle.y - fit.middle.y - from.panY) * growth;
		const spareX = Math.max(0, (fit.shown.width * this.zoom - fit.room.width) / 2);
		const spareY = Math.max(0, (fit.shown.height * this.zoom - fit.room.height) / 2);
		this.panX = Math.min(spareX, Math.max(-spareX, x));
		this.panY = Math.min(spareY, Math.max(-spareY, y));
	}

	#fit(): Fit | null {
		const room = this.#element?.parentElement?.getBoundingClientRect();
		if (!room || room.width === 0 || room.height === 0) return null;
		const own = pixelsOf(this.#element);
		const scale = own ? Math.min(room.width / own.width, room.height / own.height) : 1;
		return {
			middle: { x: room.left + room.width / 2, y: room.top + room.height / 2 },
			room,
			shown: own ? { width: own.width * scale, height: own.height * scale } : room
		};
	}
}

function pixelsOf(element: HTMLElement | null): { width: number; height: number } | null {
	const [width, height] =
		element instanceof HTMLImageElement
			? [element.naturalWidth, element.naturalHeight]
			: element instanceof HTMLCanvasElement
				? [element.width, element.height]
				: [0, 0];
	return width > 0 && height > 0 ? { width, height } : null;
}
