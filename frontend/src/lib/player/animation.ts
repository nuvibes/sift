import { fetchInSession } from '$lib/api/client';

function drawFrame(canvas: HTMLCanvasElement, image: VideoFrame): void {
	if (canvas.width !== image.displayWidth) canvas.width = image.displayWidth;
	if (canvas.height !== image.displayHeight) canvas.height = image.displayHeight;
	const context = canvas.getContext('2d');
	context?.clearRect(0, 0, canvas.width, canvas.height);
	context?.drawImage(image, 0, 0);
}

export function canDriveAnimations(): boolean {
	return typeof globalThis.ImageDecoder !== 'undefined';
}

const UNSTATED_MS = 100;

export interface Animation {
	play(): void;
	pause(): void;
	close(): void;
}

export async function driveAnimation(
	url: string,
	canvas: HTMLCanvasElement,
	options: {
		held?: boolean;
		onsize?: (size: { width: number; height: number }) => void;
		onfail?: () => void;
		signal?: AbortSignal;
	} = {}
): Promise<Animation | null> {
	if (!canDriveAnimations()) return null;

	let stopped = options.held === true;
	let closed = false;
	let at = 0;
	let waiting: ReturnType<typeof setTimeout> | null = null;
	let decoder: ImageDecoder | null = null;

	const stopWaiting = () => {
		if (waiting !== null) clearTimeout(waiting);
		waiting = null;
	};

	const control: Animation = {
		play() {
			if (!stopped || closed) return;
			stopped = false;
			void step();
		},
		pause() {
			stopped = true;
			stopWaiting();
		},
		close() {
			closed = true;
			stopWaiting();
			decoder?.close();
			decoder = null;
		}
	};

	function fail(): void {
		if (closed) return;
		options.onfail?.();
		control.close();
	}

	async function step(): Promise<void> {
		if (closed || stopped || decoder === null) return;
		const track = decoder.tracks.selectedTrack;
		const count = track?.frameCount ?? 1;
		try {
			const { image } = await decoder.decode({ frameIndex: at % Math.max(1, count) });
			if (closed) {
				image.close();
				return;
			}
			drawFrame(canvas, image);
			const holds = image.duration === null ? UNSTATED_MS : image.duration / 1000;
			image.close();
			at += 1;
			if (stopped) return;
			waiting = setTimeout(() => void step(), Math.max(20, holds));
		} catch {
			fail();
		}
	}

	if (options.signal?.aborted) return control;
	options.signal?.addEventListener('abort', () => control.close(), { once: true });

	try {
		const answer = await fetchInSession(url, { signal: options.signal });
		if (!answer.ok) throw new Error(`${answer.status}`);
		const type = answer.headers.get('content-type') ?? 'image/gif';
		const data = await answer.arrayBuffer();
		if (closed) return control;
		decoder = new ImageDecoder({ data, type });
		await decoder.tracks.ready;
		if (closed) return control;
		const { image } = await decoder.decode({ frameIndex: 0 });
		if (closed) {
			image.close();
			return control;
		}
		drawFrame(canvas, image);
		options.onsize?.({ width: image.displayWidth, height: image.displayHeight });
		image.close();
		at = 1;
		if (!stopped) void step();
	} catch {
		fail();
	}

	return control;
}
