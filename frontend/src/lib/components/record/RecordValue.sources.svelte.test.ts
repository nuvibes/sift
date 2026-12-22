// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a stash-box sent with no field here, drawn under its own box's name, and the facts of a
 * file drawn from their kinds. */
import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import type { FieldKind } from '$lib/entity/records.svelte';
import RecordValue from './RecordValue.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

function draw(kind: FieldKind, value: unknown, copyable = false): HTMLElement {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(RecordValue, { target: host, props: { kind, value, copyable } });
	flushSync();
	return host;
}

describe('what a box said', () => {
	const said = (extra: Record<string, unknown>) => {
		draw('sources', [
			{ box_id: 'b1', box_name: 'StashDB', fetched_at: 1_700_000_000, record: { extra } }
		]);
		return Object.fromEntries(
			[...host.querySelectorAll('.said > div')].map((row) => [
				words(row.querySelector('dt')),
				words(row.querySelector('dd'))
			])
		);
	};

	it('is a word for each value, whatever shape it came in', () => {
		expect(
			said({
				gone: null,
				count: 3,
				list: ['a', null, { name: 'b' }],
				nothing: [null],
				named: { id: 'x9', name: 'Lantern' },
				titled: { title: 'Dusk' },
				only: { id: 'x9' },
				wrapped: { studio: { name: 'Quay' } },
				odd: { width: 4 }
			})
		).toEqual({
			gone: '\u2014',
			count: '3',
			list: 'a, b',
			nothing: '\u2014',
			named: 'Lantern',
			titled: 'Dusk',
			only: 'x9',
			wrapped: 'Quay',
			odd: '{"width":4}'
		});
		expect(words(host.querySelector('.where'))).toBe('StashDB');
		expect(words(host.querySelector('.when'))).toMatch(/^asked /);
	});

	it('is the box alone where it sent nothing more, named even when its name is gone', () => {
		draw('sources', [{ box_id: 'b1' }]);
		expect(words(host)).toBe('A stash-box');
		expect(host.querySelector('dl')).toBeNull();
	});
});

describe('a fact', () => {
	it.each([
		['depth', 10, /10/],
		['codec', 'h264', /H\.?264/i],
		['year', 1991, /^1991$/],
		['timestamp', 'not a day', /^not a day$/],
		['dimensions', '4 by 3', /^4 by 3$/]
	] as [FieldKind, unknown, RegExp][])('of kind %s reads %s', (kind, value, reads) => {
		expect(words(draw(kind, value))).toMatch(reads);
	});

	it('can be copied where the caller says so', () => {
		draw('filename', 'pier.mp4', true);
		expect(host.querySelector('button')).not.toBeNull();
		expect(words(host)).toContain('pier.mp4');
	});
});
