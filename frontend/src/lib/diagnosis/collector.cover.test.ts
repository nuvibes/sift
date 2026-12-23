// SPDX-License-Identifier: AGPL-3.0-or-later
/* An address that is not one, and two requests to the same address told apart by when they began. */
import { afterEach, expect, it, vi } from 'vitest';

import * as client from '$lib/api/client';
import { Collector, OTHER_ROUTE, routeNamer, type Page } from './collector';

afterEach(() => vi.restoreAllMocks());

it('calls an address that cannot be read none of the routes', () => {
	expect(routeNamer(['/{path:path}'])('http://[')).toBe(OTHER_ROUTE);
});

it('gives each of two requests to one address the id its own answer carried', () => {
	let feed: (entries: PerformanceEntry[]) => void = () => {};
	const page: Page = {
		now: () => 0,
		observe: (type, take) => {
			if (type === 'resource') feed = take;
			return () => {};
		},
		frame: () => 0,
		cancelFrame: () => {},
		listen: () => () => {},
		videos: () => [],
		every: () => () => {}
	};
	const listen = vi.spyOn(client, 'onAnswered').mockImplementation(() => {});
	const collector = new Collector(page);
	collector.start(['/tags']);
	const answered = listen.mock.calls[0][0]!;
	const address = `${window.location.origin}/api/tags`;
	const answer = (id: string) => new Response(null, { headers: { 'x-correlation-id': id } });
	answered(address, 10, answer('first'));
	answered(address, 50, answer('second'));

	/* The browser lists a request once it ends, so the one begun first can come last. */
	const timing = (startTime: number) => ({ name: address, startTime, duration: 5 });
	feed([timing(51), timing(11)] as unknown as PerformanceEntry[]);

	expect(
		collector.stop().requests.map((one) => [one.started_ms, one.correlation_id, one.route])
	).toEqual([
		[51, 'second', '/tags'],
		[11, 'first', '/tags']
	]);
});
