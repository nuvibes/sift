// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, it } from 'vitest';
import { shortName } from './short-name';

it.each([
	['pier.mp4', 'pier.mp4'],
	[`${'a'.repeat(28)}.mp4`, `${'a'.repeat(28)}.mp4`],
	[`harbor-${'b'.repeat(40)}-end.mp4`, `harbor-${'b'.repeat(14)}\u2026bb-end.mp4`],
	['\u{1F30A}'.repeat(33), `${'\u{1F30A}'.repeat(21)}\u2026${'\u{1F30A}'.repeat(10)}`]
])('draws %s as %s', (name, drawn) => {
	expect(shortName(name)).toBe(drawn);
});
