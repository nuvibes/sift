/** Zooming and panning one picture, for the player's still and the picture viewer: the point
 * under the pointer stays put and the pan, in screen pixels, never passes the edge. */

/** As far in as it goes. Past this a photograph is pixels rather than a picture. */
const MAX_ZOOM = 8;

/** Where one press takes you; a press toggles between this and fit. */
const STEP = MAX_ZOOM / 4;

/** How far a press may travel and still not be a drag. */
const A_PRESS_NOT_A_DRAG = 4;

/** A stepped zoom's animation, `--dur-slow`'s number. */
const GLIDE_MS = 320;

/** Where a double tap takes a picture, and a second one brings it back from. */
const TAP_ZOOM = 2.5;

/** Let go of within this of fit, a pinched picture goes the rest of the way. */
const NEARLY_FIT = 1.1;

interface Point {
	x: number;
	y: number;
}

/** The picture at fit, off its frame, since its own box is mid-glide or a frame behind the state. */
interface Fit {
	middle: Point;
	room: { width: number; height: number };
	/** What is drawn in the room: less than all of it for a picture of another shape. */
	shown: { width: number; height: number };
}

/** The fingers as they took hold, and how the picture stood. */
interface Hold {
	middle: Point;
	/** How far apart two fingers are; null for one, which only moves it. */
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
	/** How far in, where 1 is fit-to-screen. */
	zoom = $state(1);
	/** How far the picture has been moved from the middle, in screen pixels. */
	panX = $state(0);
	panY = $state(0);

	/** Whether magnifying is available here now; it sets the cursor only. */
	canMagnify = $state(false);

	#element: HTMLElement | null = null;
	/** Where the picture was before the last press. See `undoStep`. */
	#beforeStep: { zoom: number; panX: number; panY: number } | null = null;
	#grabbed = $state<Grab | null>(null);
	/** Whether the pointer moved far enough during the last press to have been a drag. */
	#panned = false;
	#glideTimer: ReturnType<typeof setTimeout> | null = null;
	/* The fingers down on it, by pointer, and the picture as they hold it. */
	readonly #fingers = new Map<number, Point>();
	#hold: Hold | null = null;

	/** Whether a stepped zoom is animating; only a step animates. */
	gliding = $state(false);

	/** Whether this is magnified at all. What a caller asks to know if a gesture means something. */
	get magnified(): boolean {
		return this.zoom !== 1;
	}

	/** Whether a drag is in progress, which is what a caller draws a closed hand for. */
	get dragging(): boolean {
		return this.#grabbed !== null;
	}

	/** The cursor, so it always says what a press does. */
	get cursor(): 'zoom-in' | 'zoom-out' | 'grab' | 'grabbing' | null {
		if (this.dragging) return 'grabbing';
		if (this.canMagnify) return this.magnified ? 'zoom-out' : 'zoom-in';
		return this.magnified ? 'grab' : null;
	}

	/** What the caller writes into `scale` and `translate`, or null at fit. */
	get scale(): string | null {
		return this.magnified ? String(this.zoom) : null;
	}

	get offset(): string | null {
		return this.magnified ? `${this.panX}px ${this.panY}px` : null;
	}

	/** Point this at the element that is drawn. Called again with null when it goes away. */
	watch(element: HTMLElement | null): void {
		this.#element = element;
	}

	/** The transition for a step, or null; reduced motion overrules it in app.css. */
	get transition(): string | null {
		return this.gliding
			? 'scale var(--dur-slow) var(--ease), translate var(--dur-slow) var(--ease)'
			: null;
	}

	/** Whether the last press moved the picture. A press that panned is not a press. */
	get panned(): boolean {
		return this.#panned;
	}

	/** One press: in a step about the point, or back to fit from any zoom. */
	step(event: { clientX: number; clientY: number }): boolean {
		if (!this.#element) return false;
		// Kept so a press that turns out to be half of a double-press can be taken back. See below.
		this.#beforeStep = { zoom: this.zoom, panX: this.panX, panY: this.panY };

		if (this.magnified) {
			this.zoom = 1;
			this.panX = 0;
			this.panY = 0;
			this.#glide();
			return true;
		}

		// The point pressed stays under the pointer, as with the wheel.
		this.#about(event.clientX, event.clientY, STEP / this.zoom);
		this.zoom = STEP;
		this.#clamp();
		this.#glide();
		return true;
	}

	/** Take back the last press without animating, for the first half of a double-press. */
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

	/** Keep the point under (x, y) where it is while the picture grows by `growth`. */
	#about(x: number, y: number, growth: number): void {
		if (!this.#element) return;
		const box = this.#element.getBoundingClientRect();
		const fromMiddleX = x - (box.left + box.width / 2);
		const fromMiddleY = y - (box.top + box.height / 2);
		this.panX = this.panX + fromMiddleX - fromMiddleX * growth;
		this.panY = this.panY + fromMiddleY - fromMiddleY * growth;
	}

	/* Animate this change, cleared first so a quick second press keeps its own. */
	#glide(): void {
		if (this.#glideTimer) clearTimeout(this.#glideTimer);
		this.gliding = true;
		this.#glideTimer = setTimeout(() => {
			this.gliding = false;
			this.#glideTimer = null;
		}, GLIDE_MS);
	}

	/** Stop animating, since a wheel or drag has begun. */
	#stopGliding(): void {
		if (this.#glideTimer) clearTimeout(this.#glideTimer);
		this.#glideTimer = null;
		this.gliding = false;
	}

	/** Back to fitting the screen, centred, not being dragged. */
	reset(): void {
		this.zoom = 1;
		this.panX = 0;
		this.panY = 0;
		this.#grabbed = null;
		this.#panned = false;
		this.#beforeStep = null;
		this.#fingers.clear();
		this.#hold = null;
		/* Not animated: a new picture arriving must not show the last one shrinking. */
		this.#stopGliding();
	}

	/* How far it may move: half the overhang each way, clamped continuously. */
	#limit(): { x: number; y: number } | null {
		if (!this.#element) return null;
		const box = this.#element.getBoundingClientRect();
		// Nothing measurable yet: leave the pan alone; the next move that can measure clamps it.
		if (box.width === 0 || box.height === 0) return null;
		// The rect is the SCALED size, so the unscaled box is what it was before the transform.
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

	/** The wheel, keeping the point under the pointer; false at either end. */
	wheel(event: WheelEvent): boolean {
		if (!this.#element) return false;
		event.preventDefault();
		const next = Math.min(MAX_ZOOM, Math.max(1, this.zoom * Math.exp(-event.deltaY / 500)));
		if (next === this.zoom) return false;
		this.#stopGliding();
		this.#beforeStep = null;

		const box = this.#element.getBoundingClientRect();
		// Where the pointer is on the picture, measured from its middle, at the size it is now.
		const fromMiddleX = event.clientX - (box.left + box.width / 2);
		const fromMiddleY = event.clientY - (box.top + box.height / 2);
		const growth = next / this.zoom;

		this.panX = this.panX + fromMiddleX - fromMiddleX * growth;
		this.panY = this.panY + fromMiddleY - fromMiddleY * growth;
		this.zoom = next;

		// Never further than there is picture to see; at fit-to-screen the bound is zero.
		this.#clamp();
		return true;
	}

	/** Begin a drag. Ignored where there is nothing to move, or on a button that means something else. */
	grab(event: PointerEvent): void {
		// Only the primary button: the other two open menus.
		if (event.button !== 0) return;
		this.#panned = false;
		if (!this.magnified) return;
		event.preventDefault();
		this.#stopGliding();
		this.#grabbed = { x: event.clientX, y: event.clientY, panX: this.panX, panY: this.panY };
		/* Captured, so a pan continues past the box's edge; asked for, since tests lack it. */
		if (event.currentTarget instanceof HTMLElement) {
			event.currentTarget.setPointerCapture?.(event.pointerId);
		}
	}

	/** Carry a drag on. One screen pixel of pointer is one screen pixel of picture. */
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

	/** End a drag. Answers whether one was in progress. */
	release(event: PointerEvent): boolean {
		if (!this.#grabbed) return false;
		this.#grabbed = null;
		if (event.currentTarget instanceof HTMLElement) {
			event.currentTarget.releasePointerCapture?.(event.pointerId);
		}
		return true;
	}

	/* --- Fingers: two scale it about the point between them, one moves it once it is magnified. */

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

	/** A finger lifted; whichever is left takes hold anew, so the picture does not jump to it. */
	touchEnd(event: PointerEvent): void {
		if (!this.#fingers.delete(event.pointerId)) return;
		this.#takeHold();
		if (this.#fingers.size === 0 && this.magnified && this.zoom < NEARLY_FIT) this.#home();
	}

	/** A double tap: in about the point tapped, or back to fit from any zoom. */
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

	/** Keep what was under `from.middle` under `to`, at the new zoom. */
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

/** The picture's own size, or null while it has none. */
function pixelsOf(element: HTMLElement | null): { width: number; height: number } | null {
	const [width, height] =
		element instanceof HTMLImageElement
			? [element.naturalWidth, element.naturalHeight]
			: element instanceof HTMLCanvasElement
				? [element.width, element.height]
				: [0, 0];
	return width > 0 && height > 0 ? { width, height } : null;
}
