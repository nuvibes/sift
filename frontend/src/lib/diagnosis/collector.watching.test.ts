// SPDX-License-Identifier: AGPL-3.0-or-later
/* The collector over the real page: a playing video's stalls and dropped frames, long tasks, and
 * what the browser says of its device. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { Collector, deviceSaid } from './collector';

let clock: number;
let feeds: Map<string, (entries: object[]) => void>;
let released: string[];
let frames: ((at: number) => void)[];

class Observer {
	static supportedEntryTypes = ['longtask'];
	private type = '';
	constructor(private take: (list: { getEntries(): object[] }) => void) {}
	observe({ type }: { type: string }) {
		this.type = type;
		feeds.set(type, (entries) => this.take({ getEntries: () => entries }));
	}
	disconnect() {
		released.push(this.type);
	}
}

function playing(over: object = {}): HTMLVideoElement {
	const video = document.createElement('video');
	Object.assign(video, {
		getVideoPlaybackQuality: () => ({ droppedVideoFrames: 3, totalVideoFrames: 240 })
	});
	Object.defineProperties(
		video,
		Object.fromEntries(
			Object.entries({ paused: false, currentTime: 4, ...over }).map(([name, value]) => [
				name,
				{ value, configurable: true }
			])
		)
	);
	document.body.append(video);
	return video;
}

beforeEach(() => {
	vi.useFakeTimers();
	clock = 0;
	feeds = new Map();
	released = [];
	frames = [];
	vi.spyOn(performance, 'now').mockImplementation(() => clock);
	vi.stubGlobal('PerformanceObserver', Observer);
	vi.stubGlobal('requestAnimationFrame', (step: (at: number) => void) => frames.push(step));
	vi.stubGlobal('cancelAnimationFrame', vi.fn());
});

afterEach(() => {
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	vi.useRealTimers();
	document.body.innerHTML = '';
});

describe('a playing video', () => {
	it('is measured by its stalls, its dropped frames and its bitrate', () => {
		const video = playing({ webkitVideoDecodedByteCount: 2_000_000 });
		const collector = new Collector();
		collector.start([]);

		clock = 1000;
		video.dispatchEvent(new Event('waiting'));
		video.dispatchEvent(new Event('waiting'));
		clock = 1400;
		video.dispatchEvent(new Event('playing'));
		video.dispatchEvent(new Event('playing'));
		vi.advanceTimersByTime(1000);

		expect(collector.stop().videos).toEqual([
			{ stalls: 1, stalled_ms: 400, dropped: 3, total: 240, bitrate_bps: 4_000_000 }
		]);
	});

	it('counts a stall it never came out of up to Stop', () => {
		const video = playing();
		const collector = new Collector();
		collector.start([]);
		video.dispatchEvent(new Event('waiting'));
		clock = 2500;

		expect(collector.stop().videos[0]).toMatchObject({ stalls: 1, stalled_ms: 2500 });
	});

	it('is left out while it has never played, and other elements always', () => {
		playing({ paused: true });
		const picture = document.body.appendChild(document.createElement('img'));
		const collector = new Collector();
		collector.start([]);
		picture.dispatchEvent(new Event('waiting'));
		expect(collector.stop().videos).toEqual([]);
	});

	it('is not watched after Stop', () => {
		const video = playing({ paused: true });
		const collector = new Collector();
		collector.start([]);
		collector.stop();
		video.dispatchEvent(new Event('waiting'));
		expect(collector.stop().videos).toEqual([]);
	});
});

describe('long tasks and frames', () => {
	it('keeps each long task from Start, where the browser tells of them', () => {
		clock = 500;
		const collector = new Collector();
		collector.start([]);
		expect([...feeds.keys()]).toEqual(['longtask']);
		feeds.get('longtask')!([
			{ startTime: 800, duration: 120 },
			{ startTime: 400, duration: 60 }
		]);

		expect(collector.stop().long_tasks).toEqual([
			{ started_ms: 300, duration_ms: 120 },
			{ started_ms: 0, duration_ms: 60 }
		]);
		expect(released).toEqual(['longtask']);
	});

	it('watches frames from a scroll until it settles, then waits for the next', () => {
		const collector = new Collector();
		collector.start([]);
		document.dispatchEvent(new Event('scroll'));
		document.dispatchEvent(new Event('scroll'));
		expect(frames).toHaveLength(1);

		frames.shift()!(16);
		frames.shift()!(600);
		expect(frames).toHaveLength(0);

		clock = 5000;
		document.dispatchEvent(new Event('scroll'));
		frames.shift()!(5016);
		expect(collector.stop().frames).toMatchObject({ frames: 1, slow_frames: 1, worst_ms: 584 });
		expect(cancelAnimationFrame).toHaveBeenCalledTimes(1);
	});
});

describe('the device', () => {
	afterEach(() => {
		for (const name of ['connection', 'deviceMemory', 'hardwareConcurrency']) {
			Reflect.deleteProperty(navigator, name);
		}
	});

	const says = (name: string, value: unknown) =>
		Object.defineProperty(navigator, name, { value, configurable: true });

	it('is what the browser says, and nothing where it says nothing it can be held to', () => {
		says('hardwareConcurrency', 8);
		says('deviceMemory', 16);
		says('connection', { effectiveType: '3g' });
		expect(deviceSaid()).toEqual({ cores: 8, memory_gb: 16, connection: '3g' });

		says('hardwareConcurrency', 0);
		says('deviceMemory', undefined);
		says('connection', { effectiveType: 'carrier pigeon' });
		expect(deviceSaid()).toEqual({ cores: null, memory_gb: null, connection: null });
	});
});
