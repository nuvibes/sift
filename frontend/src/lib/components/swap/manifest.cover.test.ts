/* What a collection's row says, why a file was not added, and what a landed row opens. */
import { expect, it } from 'vitest';
import { groupContext, landedHref, refusedWords } from './manifest';
import type { ManifestGroup } from './wire';

const group = (over: Partial<ManifestGroup>) =>
	({
		kind: 'person',
		local_id: null,
		usernames: 0,
		faces: 0,
		have: null,
		...over
	}) as ManifestGroup;

it('says what a collection and a Photo Set are, beside their faces', () => {
	expect(groupContext(group({ kind: 'collection', faces: 1 }))).toBe('Collection \u00b7 1 face');
	expect(groupContext(group({ kind: 'photo_set' }))).toBe('Photo Set');
	expect(groupContext(group({ kind: 'loose' }))).toBe('');
});

it('says why each refused file was not added', () => {
	expect(refusedWords('landing')).toBe("Sift couldn't add this file to your library.");
	expect(refusedWords('strip')).toContain(
		"Sift didn't add this file, because it couldn't remove its GPS location"
	);
	expect(refusedWords('bytes')).toContain(
		"Sift didn't add this file, because it doesn't match the one the other person offered"
	);
});

it('opens a landed person or Site on its page, and nothing before it is filed or for the rest', () => {
	expect(landedHref(group({ local_id: 'p1' }))).toBe('/people/p1');
	expect(landedHref(group({ kind: 'site', local_id: 's1' }))).toBe('/sites/s1');
	expect(landedHref(group({}))).toBeNull();
	expect(landedHref(group({ kind: 'collection', local_id: 'c1' }))).toBeNull();
});
