import { afterEach, describe, expect, it, vi } from 'vitest';
import { Collector, OTHER_ROUTE, SLOW_FRAME_MS, routeNamer, type Page } from './collector';
import * as client from '$lib/api/client';

const ID = '01HX0000000000000000000001';

/* A page whose every observer, listener and timer is counted, so Stop can be seen to let go. */
function fakePage() {
	let clock = 0;
	const live = new Set<string>();
	const takers = new Map<string, (entries: PerformanceEntry[]) => void>();
	const frames: ((at: number) => void)[] = [];
	const page: Page = {
		now: () => clock,
		observe(type, take) {
			live.add(`observe:${type}`);
			takers.set(type, take);
			return () => live.delete(`observe:${type}`);
		},
		frame(step) {
			frames.push(step);
			return frames.length;
		},
		cancelFrame: () => undefined,
		listen(_target, type) {
			live.add(`listen:${type}`);
			return () => live.delete(`listen:${type}`);
		},
		videos: () => [],
		every() {
			live.add('every');
			return () => live.delete('every');
		}
	};
	return {
		page,
		live,
		feed: (type: string, entries: object[]) =>
			takers.get(type)?.(entries as unknown as PerformanceEntry[]),
		tick: (ms: number) => (clock += ms),
		frames
	};
}

function timing(name: string, startTime: number, extra: Partial<PerformanceResourceTiming> = {}) {
	return {
		name: `${window.location.origin}${name}`,
		startTime,
		requestStart: startTime + 1,
		responseStart: startTime + 900,
		responseEnd: startTime + 950,
		duration: 950,
		transferSize: 2000,
		...extra
	};
}

afterEach(() => client.onAnswered(null));

describe('the browser half of a recording', () => {
	it('watches nothing before Start and lets go of every observer on Stop', () => {
		const fake = fakePage();
		const collector = new Collector(fake.page);
		expect(fake.live.size).toBe(0);
		collector.start(['/assets/{asset_id}']);
		expect(collector.watching).toBe(true);
		expect(fake.live.size).toBeGreaterThan(0);
		collector.stop();
		expect(fake.live.size).toBe(0);
		expect(collector.watching).toBe(false);
	});

	it('stops listening to answers on Stop', () => {
		const listen = vi.spyOn(client, 'onAnswered');
		const collector = new Collector(fakePage().page);
		collector.start([]);
		collector.stop();
		expect(listen).toHaveBeenLastCalledWith(null);
		listen.mockRestore();
	});

	it('names a request by the route template, never its ids or query', () => {
		const name = routeNamer(['/assets/{asset_id}', '/assets/{asset_id}/stream', '/assets']);
		expect(name(`${window.location.origin}/api/assets/42?q=x`)).toBe('/assets/{asset_id}');
		expect(name(`${window.location.origin}/api/assets/42/stream`)).toBe(
			'/assets/{asset_id}/stream'
		);
		expect(name('https://elsewhere.example/api/assets')).toBe(OTHER_ROUTE);
		expect(name(`${window.location.origin}/api/unknown/thing`)).toBe(OTHER_ROUTE);
	});

	it("joins a request to the server's line by the id its answer carried", () => {
		const fake = fakePage();
		const collector = new Collector(fake.page);
		let told: client.AnswerListener | null = null;
		const listen = vi.spyOn(client, 'onAnswered').mockImplementation((one) => (told = one));
		collector.start(['/assets/{asset_id}']);
		const address = `${window.location.origin}/api/assets/7`;
		told!(address, 10, new Response(null, { headers: { 'x-correlation-id': ID } }));
		fake.feed('resource', [timing('/api/assets/7', 11), timing('/other.css', 12)]);
		const half = collector.stop();
		expect(half.requests).toHaveLength(2);
		expect(half.requests[0]).toMatchObject({
			correlation_id: ID,
			route: '/assets/{asset_id}',
			waiting_ms: 899,
			total_ms: 950
		});
		expect(half.requests[1]).toMatchObject({ correlation_id: null, route: OTHER_ROUTE });
		listen.mockRestore();
	});

	it('counts frames over the bar while scrolling, and the worst', () => {
		const fake = fakePage();
		const collector = new Collector(fake.page);
		collector.start([]);
		// The scroll listener is the page's; drive the frame loop the way a scroll would start it.
		(collector as unknown as { scrolled: () => void }).scrolled();
		for (const at of [0, 16, 32, 32 + SLOW_FRAME_MS + 30, 32 + SLOW_FRAME_MS + 46]) {
			fake.frames.shift()?.(at);
		}
		const half = collector.stop();
		expect(half.frames.frames).toBe(4);
		expect(half.frames.slow_frames).toBe(1);
		expect(half.frames.worst_ms).toBe(SLOW_FRAME_MS + 30);
	});
});
