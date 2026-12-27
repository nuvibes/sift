/*
 * One person's two tabs, every count from the one answer the page comes in. Read from the
 * source: a rendering test would pass with lazy counts restored. The counts are pinned on the server.
 */
import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

const source = readFileSync('src/lib/components/organize/IdentifiedForPerson.svelte', 'utf8');

describe('the tab counts arrive with the page', () => {
	it('takes both off the one answer', () => {
		expect(source).toContain('suggested: answer.waiting');
		expect(source).toContain('named: answer.confirmed + answer.matched');
	});

	it('never writes only the tab being shown', () => {
		expect(source).not.toContain('[show]: answer.total');
	});

	it('asks the server once for a page, not once per tab', () => {
		// One call site: a count per tab would be two requests for one screen.
		const asks = source.split('identifiedForPerson(').length - 1;
		expect(asks, 'more than one read of this person').toBe(1);
	});
});

describe('an address that names no tab lands on one with something on it', () => {
	/* An address naming no tab opens the first one with something on it; the guesses win when there are any. */
	it('falls back to the first tab the counts say is not empty', () => {
		expect(source).toContain('asked ??');
		expect(source).toContain('(counts as Record<Shown, number>)[one.key] > 0');
	});

	it('still answers the guesses before the counts have arrived', () => {
		// Null until the first answer lands.
		expect(source).toContain("counts === null\n\t\t\t\t? 'suggested'");
	});
});

describe('the mark on a face card', () => {
	/* The glyph itself is drawn in `IdentifiedForPerson.marks.test.ts`. */
	it('puts it in the card, to the left of the timestamp', () => {
		const foot = source.slice(source.indexOf('<span class="foot">'));
		expect(foot.indexOf('class="marks"')).toBeLessThan(foot.indexOf('class="when"'));
		expect(source).not.toContain('.learned {\n\t\tposition: absolute');
	});
});

describe('the way back is the tab it was opened from', () => {
	it('reads the origin off the address and hands it to the trail', () => {
		expect(source).toContain("address.url.searchParams.get('via')");
		expect(source).toContain('tabOpenedFrom(');
	});
});

describe('the tab carries its own two answers', () => {
	it('offers its acts on the tab, through the doors that ask the PERSON', () => {
		// The functions in `$lib/people/faces.svelte` carry the addresses.
		for (const door of [
			'rejectNamed(personId, body)',
			'confirmLookAlikes(personId, body)',
			'rejectLookAlikes(personId, body)'
		]) {
			expect(source).toContain(door);
		}
	});

	it('sends the scope for the server to honour, with the faces only when it is not the tab', () => {
		/* The whole tab names no faces: that set is the server's to know. */
		expect(source).toContain("scope === 'all' ? { scope } : { scope, track_ids: [...ids] }");
	});

	it("wears the group screen's control, on the tab line", () => {
		/* Shaped like "Add as person" on a group (`PileDetail`). */
		expect(source).toContain('`Yes (${leadCount.toLocaleString()})`');
		expect(source).toContain("{ yes: true, id: 'yes', label: 'Yes'");
		expect(source).toContain("{ yes: false, id: 'no', label: 'No'");
		expect(source).toContain('on this page`');
		expect(source).toContain("'Nothing is selected'");
		expect(source).toContain('in this tab`');
		expect(source).not.toContain('<div class="bar">');
	});
});

describe('the No dialog agrees with how many faces it is about', () => {
	/* One selected face is not told "every one of them". */
	it('says the one face, not every one of them, when there is one', () => {
		expect(source).toContain(
			"pendingNo?.count === 1\n\t\t? `The face loses the name, and Sift won't suggest ${personName || 'that person'} for this face again. `"
		);
	});

	it('keeps the plural sentence for several', () => {
		expect(source).toContain(
			": `Each face loses the name, and Sift won't suggest ${personName || 'that person'} for these faces again. `)"
		);
	});
});
