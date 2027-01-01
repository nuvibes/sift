import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const destroy = vi.fn();
const loadSource = vi.fn();
const attachMedia = vi.fn();
const construct = vi.fn();
const startLoad = vi.fn();
const recoverMediaError = vi.fn();

let handlers: Record<string, (event: string, data: unknown) => void> = {};

vi.mock('hls.js', () => {
	class FakeHls {
		constructor(config: unknown) {
			construct(config);
		}
		loadSource = loadSource;
		attachMedia = attachMedia;
		destroy = destroy;
		startLoad = startLoad;
		recoverMediaError = recoverMediaError;
		on(event: string, handler: (event: string, data: unknown) => void) {
			handlers[event] = handler;
		}
		static isSupported = () => true;
		static Events = { ERROR: 'hlsError' };
		static ErrorTypes = {
			NETWORK_ERROR: 'networkError',
			MEDIA_ERROR: 'mediaError',
			OTHER_ERROR: 'otherError'
		};
	}
	return { default: FakeHls };
});

const nativeHls = vi.fn(() => false);
vi.mock('./capabilities', () => {
	const reported = () => ({
		video_codecs: ['h264', 'hevc'],
		video_codecs_10bit: ['hevc'],
		audio_codecs: ['aac'],
		containers: ['mp4']
	});
	return {
		capabilities: reported,
		capabilitiesWithout: (codec: string | null | undefined) => {
			const all = reported();
			return {
				...all,
				video_codecs: all.video_codecs.filter((one) => one !== codec),
				video_codecs_10bit: all.video_codecs_10bit.filter((one) => one !== codec)
			};
		},
		playsHlsNatively: () => nativeHls()
	};
});

const post = vi.fn();
vi.mock('$lib/api/client', () => ({
	api: { post: (path: string, options: unknown) => post(path, options) }
}));

import {
	afterTheFrame,
	attach,
	changeQuality,
	directFailure,
	planForWithout,
	hlsIsSupported,
	planFor,
	startAt,
	type PlaybackPlan,
	type Quality
} from './playback';

function plan(overrides: Partial<PlaybackPlan> = {}): PlaybackPlan {
	return {
		route: 'transcode',
		reason: '',
		copy_kind: null,
		url: '/api/assets/abc/hls/index.m3u8',
		scale_height: null,
		projected_realtime: 2,
		streamable: true,
		duration_ms: 10_000,
		resume_ms: null,
		view_at_ms: 2000,
		qualities: [],
		unreadable: null,
		scan_queued: false,
		...overrides
	};
}

function video(): HTMLVideoElement {
	return document.createElement('video');
}

beforeEach(() => {
	nativeHls.mockReturnValue(false);
});

afterEach(() => {
	vi.clearAllMocks();
	handlers = {};
});

function fail(type: string) {
	handlers['hlsError']?.('hlsError', { fatal: true, type });
}

describe('direct play', () => {
	it('points the element straight at the file and loads no player', () => {
		const element = video();

		attach(element, plan({ route: 'direct', url: '/api/assets/abc/stream' }));

		expect(element.src).toContain('/api/assets/abc/stream');
		expect(loadSource).not.toHaveBeenCalled();
	});

	it('lets go of the file when the player closes', () => {
		const element = video();

		attach(element, plan({ route: 'direct', url: '/api/assets/abc/stream' })).detach();

		expect(element.getAttribute('src')).toBeNull();
	});

	it.each(['remux', 'unread'] as const)(
		'plays a %s plan the same way, never through hls.js',
		(route) => {
			const element = video();

			attach(element, plan({ route, url: '/api/assets/abc/stream' }));

			expect(element.src).toContain('/api/assets/abc/stream');
			expect(construct).not.toHaveBeenCalled();
			expect(loadSource).not.toHaveBeenCalled();
		}
	);
});

describe('native HLS', () => {
	it('is preferred over the JavaScript player where the browser has it', () => {
		nativeHls.mockReturnValue(true);
		const element = video();

		attach(element, plan());

		expect(element.src).toContain('index.m3u8');
		expect(loadSource).not.toHaveBeenCalled();
	});
});

describe('hls.js', () => {
	it('is used for a segmented stream where the browser has no native HLS', () => {
		const element = video();

		attach(element, plan());

		expect(loadSource).toHaveBeenCalledWith('/api/assets/abc/hls/index.m3u8');
		expect(attachMedia).toHaveBeenCalledWith(element);
	});

	it('is torn down when the player closes', () => {
		attach(video(), plan()).detach();

		expect(destroy).toHaveBeenCalledOnce();
	});

	it('reads ahead of the playhead, but a bounded distance', () => {
		attach(video(), plan());

		const config = construct.mock.calls[0][0] as {
			maxBufferLength: number;
			maxMaxBufferLength: number;
		};
		expect(config.maxBufferLength).toBeGreaterThanOrEqual(20);
		expect(config.maxBufferLength).toBeLessThanOrEqual(60);
		expect(config.maxMaxBufferLength).toBeGreaterThanOrEqual(config.maxBufferLength);
		expect(config.maxMaxBufferLength).toBeLessThanOrEqual(120);
	});

	it('unpacks the stream in a worker loaded from its own file, not a blob', () => {
		attach(video(), plan());

		const config = construct.mock.calls[0][0] as { workerPath: unknown };
		expect(config.workerPath).toEqual(expect.stringContaining('hls.worker'));
	});

	it('sends the session with every segment request', () => {
		attach(video(), plan());

		const config = construct.mock.calls[0][0] as {
			xhrSetup: (xhr: { withCredentials: boolean }) => void;
		};
		const xhr = { withCredentials: false };
		config.xhrSetup(xhr);

		expect(xhr.withCredentials).toBe(true);
	});

	it('reports whether it can run here at all', () => {
		expect(hlsIsSupported()).toBe(true);
	});

	it('retries a network failure rather than giving up on it', () => {
		attach(video(), plan());

		fail('networkError');

		expect(startLoad).toHaveBeenCalledOnce();
		expect(destroy).not.toHaveBeenCalled();
	});

	it('tries to recover a media failure before giving up', () => {
		attach(video(), plan());

		fail('mediaError');

		expect(recoverMediaError).toHaveBeenCalledOnce();
		expect(destroy).not.toHaveBeenCalled();
	});

	it('says so when it cannot recover, rather than stalling silently', () => {
		const said: string[] = [];
		attach(video(), plan(), (message) => said.push(message));

		fail('otherError');

		expect(destroy).toHaveBeenCalledOnce();
		expect(said).toHaveLength(1);
	});

	it('ignores a non-fatal error', () => {
		attach(video(), plan());

		handlers['hlsError']?.('hlsError', { fatal: false, type: 'networkError' });

		expect(startLoad).not.toHaveBeenCalled();
		expect(destroy).not.toHaveBeenCalled();
	});
});

describe('after the frame is on screen', () => {
	it('waits for the element to present its frame, where the browser can say', () => {
		let present: (() => void) | null = null;
		const element = Object.assign(video(), {
			requestVideoFrameCallback: (callback: () => void) => {
				present = callback;
				return 1;
			}
		});
		const go = vi.fn();
		afterTheFrame(element, go);
		expect(go).not.toHaveBeenCalled();
		present!();
		expect(go).toHaveBeenCalledOnce();
	});

	it('goes immediately where it cannot', () => {
		const go = vi.fn();
		afterTheFrame(null, go);
		expect(go).toHaveBeenCalledOnce();
	});
});

describe('asking for a plan', () => {
	it('tells the server what this browser can decode, and gives the ask a deadline', () => {
		post.mockResolvedValue(plan());

		void planFor('abc');

		expect(post).toHaveBeenCalledWith('/assets/abc/playback', {
			body: {
				video_codecs: ['h264', 'hevc'],
				video_codecs_10bit: ['hevc'],
				audio_codecs: ['aac'],
				containers: ['mp4']
			},
			signal: expect.any(AbortSignal)
		});
	});

	it('can ask again without a codec the browser said it played and then did not', () => {
		post.mockResolvedValue(plan());

		void planForWithout('abc', 'hevc');

		expect(post).toHaveBeenCalledWith('/assets/abc/playback', {
			body: {
				video_codecs: ['h264'],
				video_codecs_10bit: [],
				audio_codecs: ['aac'],
				containers: ['mp4']
			},
			signal: expect.any(AbortSignal)
		});
	});
});

describe('a direct play that fails', () => {
	function brokenOn(element: HTMLVideoElement, code: number) {
		Object.defineProperty(element, 'error', { value: { code }, configurable: true });
	}

	it('is reported through the same handler a streaming failure is', () => {
		const element = video();
		const heard: string[] = [];

		attach(element, plan({ route: 'direct', url: '/api/assets/abc/stream' }), (message) =>
			heard.push(message)
		);
		brokenOn(element, 4);
		element.dispatchEvent(new Event('error'));

		expect(heard).toEqual(["Your browser couldn't play this file."]);
	});

	it('is not heard after the player has let go of the file', () => {
		const element = video();
		const heard: string[] = [];

		attach(element, plan({ route: 'direct', url: '/api/assets/abc/stream' }), (message) =>
			heard.push(message)
		).detach();
		element.dispatchEvent(new Event('error'));

		expect(heard).toEqual([]);
	});

	it('says what the element said, in a sentence', () => {
		const element = video();
		brokenOn(element, 2);
		expect(directFailure(element)).toContain('connection');
		brokenOn(element, 3);
		expect(directFailure(element)).toContain("couldn't");
		brokenOn(element, 1);
		expect(directFailure(element)).toContain('stopped');
	});
});

describe('where to start from', () => {
	it('goes to the place the server named', () => {
		expect(startAt(900_000, 3600)).toBe(900);
	});

	it('stays at the beginning when there is nowhere to go back to', () => {
		expect(startAt(null, 3600)).toBeNull();
		expect(startAt(undefined, 3600)).toBeNull();
		expect(startAt(0, 3600)).toBeNull();
	});

	it('will not seek a video whose length this browser does not know yet', () => {
		expect(startAt(5_000, 0)).toBeNull();
		expect(startAt(5_000, Number.NaN)).toBeNull();
		expect(startAt(5_000, Number.POSITIVE_INFINITY)).toBeNull();
	});

	it('will not land on the end of the video', () => {
		expect(startAt(3_600_000, 3600)).toBe(3599.75);
		expect(startAt(9_999_999, 3600)).toBe(3599.75);
	});

	it('leaves a video too short to hold a position alone', () => {
		expect(startAt(100, 0.2)).toBeNull();
	});
});

describe('changing quality', () => {
	function rung(overrides: Partial<Quality> = {}): Quality {
		return {
			label: '720p',
			height: 720,
			url: '/api/assets/a/hls/index.m3u8?route=transcode&height=720',
			auto: false,
			smooth: true,
			detail: null,
			route: 'transcode',
			...overrides
		};
	}

	it('attaches a converted size as a stream when the file was playing as it is', () => {
		const element = video();
		const asItIs = plan({ route: 'direct', url: '/api/assets/a/stream' });
		const first = attach(element, asItIs);

		changeQuality(element, first, asItIs, rung());

		expect(loadSource).toHaveBeenLastCalledWith(rung().url);
		expect(element.getAttribute('src')).toBeNull();
	});

	it('goes back to the file as it is from a converted size', () => {
		const element = video();
		const converted = plan({ route: 'transcode' });
		const first = attach(element, converted);
		loadSource.mockClear();

		changeQuality(
			element,
			first,
			converted,
			rung({ route: 'direct', url: '/api/assets/a/stream', height: null })
		);

		expect(loadSource).not.toHaveBeenCalled();
		expect(element.getAttribute('src')).toBe('/api/assets/a/stream');
	});

	it('loads a file as it is on an element told to load nothing, then leaves it as it was', () => {
		const element = video();
		element.preload = 'none';
		const converted = plan({ route: 'transcode' });
		const first = attach(element, converted);

		changeQuality(
			element,
			first,
			converted,
			rung({ route: 'direct', url: '/api/assets/a/stream', height: null })
		);

		expect(element.preload, 'nothing asks for the file, so the place is never restored').toBe(
			'metadata'
		);
		element.dispatchEvent(new Event('loadedmetadata'));
		expect(element.preload).toBe('none');
	});

	it('tears the old player down before starting the new one', () => {
		const element = video();
		const first = attach(element, plan({ route: 'transcode' }));

		changeQuality(element, first, plan({ route: 'transcode' }), rung());

		expect(destroy).toHaveBeenCalledTimes(1);
		expect(loadSource).toHaveBeenLastCalledWith(rung().url);
	});

	it('keeps the place rather than starting again from the beginning', () => {
		const element = video();
		Object.defineProperty(element, 'duration', { value: 600, configurable: true });
		element.currentTime = 240;
		const first = attach(element, plan({ route: 'transcode' }));

		changeQuality(element, first, plan({ route: 'transcode' }), rung());
		element.dispatchEvent(new Event('loadedmetadata'));

		expect(element.currentTime).toBe(240);
	});

	function videoThatIs(playing: boolean) {
		const element = video();
		element.play = vi.fn(async () => undefined);
		element.pause = vi.fn();
		Object.defineProperty(element, 'paused', { value: !playing, configurable: true });
		return element;
	}

	it('leaves a paused video paused', () => {
		const element = videoThatIs(false);
		const first = attach(element, plan({ route: 'transcode' }));

		changeQuality(element, first, plan({ route: 'transcode' }), rung());
		element.dispatchEvent(new Event('loadedmetadata'));

		expect(element.play).not.toHaveBeenCalled();
		expect(element.pause).toHaveBeenCalled();
	});

	it('leaves a playing video playing', () => {
		const element = videoThatIs(true);
		const first = attach(element, plan({ route: 'transcode' }));

		changeQuality(element, first, plan({ route: 'transcode' }), rung());
		element.dispatchEvent(new Event('loadedmetadata'));

		expect(element.play).toHaveBeenCalled();
		expect(element.pause).not.toHaveBeenCalled();
	});

	it('does not seek past the end of a stream that is shorter than the position', () => {
		const element = video();
		Object.defineProperty(element, 'duration', { value: 10, configurable: true });
		element.currentTime = 240;
		const first = attach(element, plan({ route: 'transcode' }));

		changeQuality(element, first, plan({ route: 'transcode' }), rung());
		// quirk: A browser sets currentTime to zero when a new source is attached, and jsdom does not
		element.currentTime = 0;
		element.dispatchEvent(new Event('loadedmetadata'));

		expect(element.currentTime).toBe(0);
	});
});
