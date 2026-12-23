/* A GIF Sift plays itself: stopped on the frame shown, started again, and ended by a bad frame. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const answers = vi.hoisted(() => ({ fetchInSession: vi.fn() }));
vi.mock('$lib/api/client', () => answers);

import { driveAnimation, type Animation } from './animation';

const FRAMES = 3;

let decoded: number[] = [];
let released: string[] = [];
let given: unknown[] = [];
/** How long each frame holds, in microseconds, as the decoder says it. */
let holds: number | null = 40_000;
/** The frame that will not decode, and the one whose decode waits to be let go. */
let bad = -1;
let slow: { frame: number; go: () => void } | null = null;
let track: { frameCount: number } | null = { frameCount: FRAMES };
let made: Animation | null = null;

class FakeDecoder {
	tracks = { ready: Promise.resolve(), selectedTrack: track };
	constructor(init: unknown) {
		given.push(init);
	}
	async decode({ frameIndex }: { frameIndex: number }) {
		decoded.push(frameIndex);
		if (frameIndex === bad && decoded.length > 1) throw new Error('a torn frame');
		if (slow?.frame === frameIndex) {
			const waiting = slow;
			await new Promise<void>((resolve) => (waiting.go = resolve));
		}
		return {
			image: {
				displayWidth: 320,
				displayHeight: 240,
				duration: holds,
				close: () => released.push(`frame ${frameIndex}`)
			}
		};
	}
	close() {
		released.push('decoder');
	}
}

const drawImage = vi.fn();

beforeEach(() => {
	vi.useFakeTimers();
	vi.stubGlobal('ImageDecoder', FakeDecoder);
	vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
		clearRect: vi.fn(),
		drawImage
	} as unknown as ReturnType<HTMLCanvasElement['getContext']>);
	drawImage.mockReset();
	answers.fetchInSession.mockReset().mockImplementation(async () => new Response('GIF89a'));
	decoded = [];
	released = [];
	given = [];
	holds = 40_000;
	bad = -1;
	slow = null;
	track = { frameCount: FRAMES };
});

afterEach(() => {
	made?.close();
	made = null;
	vi.useRealTimers();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

async function drive(options: Parameters<typeof driveAnimation>[2] = {}): Promise<Animation> {
	made = await driveAnimation('/api/assets/a/stream', document.createElement('canvas'), options);
	if (!made) throw new Error('no decoder');
	await pass(0);
	return made;
}

const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);

describe('playing', () => {
	it('draws each frame for as long as it says, and goes round again', async () => {
		await drive();
		expect(decoded).toEqual([0, 1]);
		await pass(39);
		expect(decoded).toEqual([0, 1]);
		await pass(1);
		expect(decoded).toEqual([0, 1, 2]);
		await pass(40);
		expect(decoded).toEqual([0, 1, 2, 0]);
		expect(drawImage).toHaveBeenCalledTimes(4);
		expect(released, 'a frame was kept').toEqual(['frame 0', 'frame 1', 'frame 2', 'frame 0']);
	});

	it("holds a frame that says nothing for the format's own tenth of a second", async () => {
		holds = null;
		await drive();
		await pass(99);
		expect(decoded).toEqual([0, 1]);
		await pass(1);
		expect(decoded).toEqual([0, 1, 2]);
	});

	it('never runs faster than fifty frames a second', async () => {
		holds = 0;
		await drive();
		await pass(19);
		expect(decoded).toEqual([0, 1]);
		await pass(1);
		expect(decoded).toEqual([0, 1, 2]);
	});

	it('stays on the one frame it has when the decoder names no track', async () => {
		track = null;
		await drive();
		await pass(40);
		expect(decoded).toEqual([0, 0, 0]);
	});

	it('decodes as the kind of file the server says it is', async () => {
		answers.fetchInSession.mockResolvedValue(
			new Response('RIFF', { headers: { 'content-type': 'image/webp' } })
		);
		await drive({ held: true });
		expect(given).toEqual([{ data: expect.anything(), type: 'image/webp' }]);
	});
});

describe('stopping and starting', () => {
	it('stops on the frame shown and goes on from the next', async () => {
		const gif = await drive();
		gif.pause();
		await pass(1000);
		expect(decoded).toEqual([0, 1]);

		gif.play();
		await pass(0);
		expect(decoded).toEqual([0, 1, 2]);
	});

	it('starts one that was opened held', async () => {
		const gif = await drive({ held: true });
		await pass(1000);
		expect(decoded).toEqual([0]);
		gif.play();
		await pass(40);
		expect(decoded).toEqual([0, 1, 2]);
	});

	it('takes a second press of play as nothing', async () => {
		const gif = await drive();
		gif.play();
		gif.play();
		await pass(0);
		expect(decoded).toEqual([0, 1]);
	});

	it('does not start again once it has been let go of', async () => {
		const gif = await drive();
		gif.pause();
		gif.close();
		gif.play();
		await pass(1000);
		expect(decoded).toEqual([0, 1]);
		expect(released.at(-1)).toBe('decoder');
	});
});

describe('a frame still being decoded', () => {
	it('is let go of undrawn when the cell has moved on', async () => {
		slow = { frame: 1, go: () => {} };
		const gif = await drive();
		drawImage.mockReset();
		gif.close();
		slow.go();
		await pass(1000);
		expect(drawImage).not.toHaveBeenCalled();
		expect(released).toEqual(['frame 0', 'decoder', 'frame 1']);
		expect(decoded).toEqual([0, 1]);
	});

	it('is drawn, and nothing after it, when it is stopped meanwhile', async () => {
		slow = { frame: 1, go: () => {} };
		const gif = await drive();
		gif.pause();
		slow.go();
		await pass(1000);
		expect(drawImage).toHaveBeenCalledTimes(2);
		expect(decoded).toEqual([0, 1]);
	});
});

describe('a frame that will not decode', () => {
	it('ends the GIF, says so once, and lets the decoder go', async () => {
		bad = 2;
		const onfail = vi.fn();
		await drive({ onfail });
		expect(onfail).not.toHaveBeenCalled();
		await pass(1000);
		expect(onfail).toHaveBeenCalledOnce();
		expect(decoded).toEqual([0, 1, 2]);
		expect(released).toEqual(['frame 0', 'frame 1', 'decoder']);
	});
});
