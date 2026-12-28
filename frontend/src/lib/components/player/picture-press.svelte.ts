/**
 * Pressing and magnifying the moving picture. A press plays or pauses, unless it was the end of a
 * pan; a double press fills the screen or empties it; and while the screen is filled the wheel and
 * a drag magnify and move the picture, by the same `Zoomable` a photograph has. Not in a window,
 * where the wheel scrolls the page and a drag takes the file out to another application.
 *
 * On a phone a finger's tap brings the controls back where they have gone, else plays or pauses;
 * two on the left or right third skip, so a tap there waits to see whether it is the first of two.
 */

import { Zoomable } from '$lib/components/common';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { getStage } from './stage.svelte';
import { TAP_AGAIN_MS, Taps } from './taps';

/** The stage a player is drawn in. */
type Stage = NonNullable<ReturnType<typeof getStage>>;

/** What the presses read and drive in the player. */
interface PressParts {
	video(): HTMLVideoElement | null;
	/** The file being watched: a new one starts again at fit-to-screen. */
	watching(): string;
	frame(): Stage | null;
	/** Play or pause. */
	toggle(): void;
	/** Go this many seconds on, or back. */
	skip(seconds: number): void;
}

const TAP_SKIP_SECONDS = 10;

export class PicturePress {
	readonly view = new Zoomable();
	/* Whether the pointer moved between down and up: the end of a pan is not a press. */
	private panned = false;
	/* Whether the last press was a finger: a tap is play and pause, and two are not a fill. */
	private byFinger = false;
	private parts: PressParts;
	private taps = new Taps();
	private waiting: ReturnType<typeof setTimeout> | undefined;

	/** Constructed while the player initialises, because it keeps effects of its own. */
	constructor(parts: PressParts) {
		this.parts = parts;
		$effect(() => {
			this.view.watch(parts.video());
		});
		/* A new file, or the end of fullscreen, starts again at fit-to-screen. */
		$effect(() => {
			void parts.watching();
			void parts.frame()?.isFullscreen;
			this.view.reset();
			return () => clearTimeout(this.waiting);
		});
	}

	wheel(event: WheelEvent): void {
		const frame = this.parts.frame();
		if (!frame?.isFullscreen) return;
		// Only a wheel that did something wakes the controls.
		if (this.view.wheel(event)) frame.wake();
	}

	grab(event: PointerEvent): void {
		this.panned = false;
		this.byFinger = event.pointerType === 'touch';
		if (!this.parts.frame()?.isFullscreen) return;
		this.view.grab(event);
	}

	drag(event: PointerEvent): void {
		if (this.view.dragging) this.panned = true;
		this.view.drag(event);
	}

	press(event: MouseEvent): void {
		if (this.panned) {
			this.panned = false;
			return;
		}
		const frame = this.parts.frame();
		if (this.byFinger && phoneWidth.yes && frame) this.tap(event, frame);
		else this.parts.toggle();
	}

	private tap(event: MouseEvent, frame: Stage): void {
		const third = Math.floor((event.clientX / window.innerWidth) * 3);
		const again = this.taps.count(event) > 1;
		clearTimeout(this.waiting);
		if (again && third !== 1) {
			this.parts.skip(third < 1 ? -TAP_SKIP_SECONDS : TAP_SKIP_SECONDS);
			return;
		}
		const shown = frame.showing;
		frame.wake();
		if (!shown) return;
		if (third === 1) this.parts.toggle();
		else this.waiting = setTimeout(() => this.parts.toggle(), TAP_AGAIN_MS);
	}

	/* The zoom goes back on the way: magnifying is offered only while the screen is filled. */
	pressTwice(): void {
		if (this.byFinger) return;
		this.view.reset();
		this.parts.frame()?.toggleFullscreen();
	}
}
