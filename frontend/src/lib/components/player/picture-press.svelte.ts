import { Zoomable } from '$lib/components/common/zoom.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { getStage } from './stage.svelte';
import { TAP_AGAIN_MS, Taps } from './taps';

type Stage = NonNullable<ReturnType<typeof getStage>>;

interface PressParts {
	video(): HTMLVideoElement | null;
	watching(): string;
	frame(): Stage | null;
	toggle(): void;
	skip(seconds: number): void;
}

const TAP_SKIP_SECONDS = 10;

export class PicturePress {
	readonly view = new Zoomable();
	private panned = false;
	private byFinger = false;
	private parts: PressParts;
	private taps = new Taps();
	private waiting: ReturnType<typeof setTimeout> | undefined;

	constructor(parts: PressParts) {
		this.parts = parts;
		$effect(() => {
			this.view.watch(parts.video());
		});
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

	pressTwice(): void {
		if (this.byFinger) return;
		this.view.reset();
		this.parts.frame()?.toggleFullscreen();
	}
}
