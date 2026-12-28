import { describe, expect, it } from 'vitest';

import { originOf } from './originof';

describe('originOf', () => {
	it('is the origin of the page asking, without the rest of its address', () => {
		expect(originOf('http://192.168.1.20:5171/people/1?tab=files')).toBe(
			'http://192.168.1.20:5171'
		);
	});

	it.each(['not an address', 'data:text/plain,hello', 'about:blank'])(
		'is nothing for %s, which has none',
		(url) => {
			expect(originOf(url)).toBeNull();
		}
	);
});
