/*
 * What this browser keeps while a recording runs, in memory only: its own requests to Sift by
 * route template and correlation id, long tasks, frame pacing while scrolling, and a playing
 * video's stalls and dropped frames. Nothing is observed before Start or after Stop.
 */
import type { components } from '$lib/api/schema';
import { API_PREFIX, onAnswered } from '$lib/api/client';

export type BrowserHalf = components['schemas']['BrowserHalf'];
type BrowserRequest = components['schemas']['BrowserRequest'];
type Video = components['schemas']['RecordedVideo'];

/** What the server bounds each list at; past these the rest are left out here. */
const MOST_REQUESTS = 3000;
const MOST_LONG_TASKS = 1000;
const MOST_VIDEOS = 8;

/** A frame slower than this while scrolling is a visible stutter. */
export const SLOW_FRAME_MS = 50;

/** Frames are watched this long after the last scroll. */
const SCROLL_SETTLES_MS = 500;

const VIDEO_LOOK_MS = 1000;

/** What a request is called when it is none of the server's own routes. */
export const OTHER_ROUTE = 'other';

/* A template as a pattern: `{asset_id}` one segment, `{path:path}` any number. */
function compiled(template: string): { pattern: RegExp; template: string; weight: number } {
	const parts = template.split(/(\{[^}]+\})/);
	let source = '';
	let literal = 0;
	for (const part of parts) {
		if (part.startsWith('{')) source += part.endsWith(':path}') ? '.+' : '[^/]+';
		else {
			source += part.replace(/[.*+?^$()|[\]\\]/g, '\\$&');
			literal += part.length;
		}
	}
	return { pattern: new RegExp(`^${source}$`), template, weight: literal };
}

/** Names an address by the template the server's own log gives its route, never by its ids. */
export function routeNamer(templates: readonly string[]): (address: string) => string {
	const all = templates.map(compiled).sort((a, b) => b.weight - a.weight);
	return (address) => {
		let path: string;
		try {
			const url = new URL(address, window.location.origin);
			if (url.origin !== window.location.origin) return OTHER_ROUTE;
			path = url.pathname;
		} catch {
			return OTHER_ROUTE;
		}
		const served = path.startsWith(`${API_PREFIX}/`) ? path.slice(API_PREFIX.length) : path;
		return all.find((one) => one.pattern.test(served))?.template ?? OTHER_ROUTE;
	};
}

interface Answer {
	address: string;
	askedAt: number;
	correlationId: string | null;
}

interface VideoSeen {
	stalls: number;
	stalledSince: number | null;
	stalledMs: number;
	dropped: number;
	total: number;
	bitrate: number | null;
}

/** The hooks a collector reaches the page through, swapped in a test. */
export interface Page {
	now(): number;
	observe(type: string, take: (entries: PerformanceEntry[]) => void): (() => void) | null;
	frame(step: (at: number) => void): number;
	cancelFrame(id: number): void;
	listen(target: EventTarget, type: string, handle: (event: Event) => void): () => void;
	videos(): HTMLVideoElement[];
	every(ms: number, run: () => void): () => void;
}

const BROWSER_PAGE: Page = {
	now: () => performance.now(),
	observe(type, take) {
		if (!PerformanceObserver.supportedEntryTypes?.includes(type)) return null;
		const observer = new PerformanceObserver((list) => take(list.getEntries()));
		observer.observe({ type, buffered: false });
		return () => observer.disconnect();
	},
	frame: (step) => requestAnimationFrame(step),
	cancelFrame: (id) => cancelAnimationFrame(id),
	listen(target, type, handle) {
		const options = { capture: true, passive: true };
		target.addEventListener(type, handle, options);
		return () => target.removeEventListener(type, handle, options);
	},
	videos: () => [...document.querySelectorAll('video')],
	every(ms, run) {
		const id = setInterval(run, ms);
		return () => clearInterval(id);
	}
};

export class Collector {
	private zero = 0;
	private resources: PerformanceResourceTiming[] = [];
	private answers: Answer[] = [];
	private longTasks: { started_ms: number; duration_ms: number }[] = [];
	private frames = { frames: 0, slow_frames: 0, slow_frames_ms: 0, worst_ms: 0 };
	private seen = new Map<HTMLVideoElement, VideoSeen>();
	private undo: (() => void)[] = [];
	private looping: number | null = null;
	private lastFrame: number | null = null;
	private lastScroll = 0;
	private name: (address: string) => string = () => OTHER_ROUTE;

	constructor(private readonly page: Page = BROWSER_PAGE) {}

	/** Whether anything is being watched right now. */
	get watching(): boolean {
		return this.undo.length > 0;
	}

	start(templates: readonly string[]): void {
		this.stop();
		this.zero = this.page.now();
		this.name = routeNamer(templates);
		this.resources = [];
		this.answers = [];
		this.longTasks = [];
		this.frames = { frames: 0, slow_frames: 0, slow_frames_ms: 0, worst_ms: 0 };
		this.seen = new Map();
		const resources = this.page.observe('resource', (entries) => {
			for (const one of entries) {
				if (this.resources.length < MOST_REQUESTS)
					this.resources.push(one as PerformanceResourceTiming);
			}
		});
		const tasks = this.page.observe('longtask', (entries) => {
			for (const one of entries) {
				if (this.longTasks.length >= MOST_LONG_TASKS) break;
				this.longTasks.push({
					started_ms: Math.max(0, one.startTime - this.zero),
					duration_ms: one.duration
				});
			}
		});
		for (const off of [resources, tasks]) if (off) this.undo.push(off);
		onAnswered((address, askedAt, response) => {
			if (this.answers.length >= MOST_REQUESTS) return;
			const correlationId = response.headers?.get('x-correlation-id') ?? null;
			this.answers.push({
				address: new URL(address, window.location.origin).href,
				askedAt,
				correlationId
			});
		});
		this.undo.push(() => onAnswered(null));
		this.undo.push(this.page.listen(document, 'scroll', () => this.scrolled()));
		this.undo.push(this.page.listen(document, 'waiting', (event) => this.stalled(event)));
		this.undo.push(this.page.listen(document, 'playing', (event) => this.resumed(event)));
		this.undo.push(this.page.every(VIDEO_LOOK_MS, () => this.lookAtVideos()));
		this.undo.push(() => {
			if (this.looping !== null) this.page.cancelFrame(this.looping);
			this.looping = null;
			this.lastFrame = null;
		});
	}

	/** Every observer and listener let go, and what was kept handed over. */
	stop(): Omit<BrowserHalf, 'probe' | 'device'> {
		if (this.watching) this.lookAtVideos();
		for (const off of this.undo.splice(0)) off();
		return {
			requests: this.requests(),
			long_tasks: this.longTasks,
			frames: this.frames,
			videos: this.videoList()
		};
	}

	private requests(): BrowserRequest[] {
		const taken = new Set<PerformanceResourceTiming>();
		const ids = new Map<PerformanceResourceTiming, string | null>();
		// Each answer finds the browser's own timing of that request: the same address, begun at or
		// after it was asked. Both are this browser's clock; the server's is never compared.
		for (const answer of this.answers) {
			const match = this.resources
				.filter(
					(one) =>
						!taken.has(one) && one.name === answer.address && one.startTime >= answer.askedAt - 1
				)
				.sort((a, b) => a.startTime - b.startTime)[0];
			if (match) {
				taken.add(match);
				ids.set(match, answer.correlationId);
			}
		}
		return this.resources
			.filter((one) => one.name.startsWith(window.location.origin))
			.map((one) => ({
				correlation_id: ids.get(one) ?? null,
				route: this.name(one.name),
				started_ms: Math.max(0, one.startTime - this.zero),
				queued_ms: one.requestStart > 0 ? Math.max(0, one.requestStart - one.startTime) : 0,
				waiting_ms: one.requestStart > 0 ? Math.max(0, one.responseStart - one.requestStart) : 0,
				download_ms: Math.max(0, one.responseEnd - (one.responseStart || one.startTime)),
				total_ms: Math.max(0, one.duration),
				transfer_bytes: Math.max(0, one.transferSize || 0)
			}));
	}

	private scrolled(): void {
		this.lastScroll = this.page.now();
		if (this.looping !== null) return;
		const step = (at: number) => {
			if (this.lastFrame !== null) {
				const took = at - this.lastFrame;
				this.frames.frames += 1;
				if (took > SLOW_FRAME_MS) {
					this.frames.slow_frames += 1;
					this.frames.slow_frames_ms += took;
					this.frames.worst_ms = Math.max(this.frames.worst_ms, took);
				}
			}
			this.lastFrame = at;
			if (at - this.lastScroll > SCROLL_SETTLES_MS) {
				this.looping = null;
				this.lastFrame = null;
				return;
			}
			this.looping = this.page.frame(step);
		};
		this.looping = this.page.frame(step);
	}

	private video(target: EventTarget | null): VideoSeen | null {
		if (!(target instanceof HTMLVideoElement)) return null;
		let seen = this.seen.get(target);
		if (!seen && this.seen.size < MOST_VIDEOS) {
			seen = { stalls: 0, stalledSince: null, stalledMs: 0, dropped: 0, total: 0, bitrate: null };
			this.seen.set(target, seen);
		}
		return seen ?? null;
	}

	private stalled(event: Event): void {
		const seen = this.video(event.target);
		if (!seen || seen.stalledSince !== null) return;
		seen.stalls += 1;
		seen.stalledSince = this.page.now();
	}

	private resumed(event: Event): void {
		const seen = this.video(event.target);
		if (!seen || seen.stalledSince === null) return;
		seen.stalledMs += this.page.now() - seen.stalledSince;
		seen.stalledSince = null;
	}

	private lookAtVideos(): void {
		for (const element of this.page.videos()) {
			if (element.paused && !this.seen.has(element)) continue;
			const seen = this.video(element);
			const quality = element.getVideoPlaybackQuality?.();
			if (!seen || !quality) continue;
			seen.dropped = quality.droppedVideoFrames;
			seen.total = quality.totalVideoFrames;
			// Chromium counts the bytes handed to the decoder: over the time played, the bitrate.
			const decoded = (element as { webkitVideoDecodedByteCount?: number })
				.webkitVideoDecodedByteCount;
			if (decoded && element.currentTime > 1) seen.bitrate = (decoded * 8) / element.currentTime;
		}
	}

	private videoList(): Video[] {
		const now = this.page.now();
		return [...this.seen.values()].map((one) => ({
			stalls: one.stalls,
			stalled_ms: one.stalledMs + (one.stalledSince === null ? 0 : now - one.stalledSince),
			dropped: one.dropped,
			total: one.total,
			bitrate_bps: one.bitrate
		}));
	}
}

/** What the browser says of its device, where it says anything. */
export function deviceSaid(): components['schemas']['RecordedDevice-Input'] {
	const nav = navigator as Navigator & {
		deviceMemory?: number;
		connection?: { effectiveType?: string };
	};
	const kinds = ['slow-2g', '2g', '3g', '4g'] as const;
	const kind = nav.connection?.effectiveType;
	return {
		cores: nav.hardwareConcurrency || null,
		memory_gb: nav.deviceMemory ?? null,
		connection: kinds.find((one) => one === kind) ?? null
	};
}
