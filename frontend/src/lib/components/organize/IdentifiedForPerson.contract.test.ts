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
		const asks = source.split('identifiedForPerson(').length - 1;
		expect(asks, 'more than one read of this person').toBe(1);
	});
});

describe('an address that names no tab lands on one with something on it', () => {
	it('falls back to the first tab the counts say is not empty', () => {
		expect(source).toContain('asked ??');
		expect(source).toContain('(counts as Record<Shown, number>)[one.key] > 0');
	});

	it('still answers the guesses before the counts have arrived', () => {
		expect(source).toContain("counts === null\n\t\t\t\t? 'suggested'");
	});
});

describe('the mark on a face card', () => {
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
		for (const door of [
			'rejectNamed(personId, body)',
			'confirmLookAlikes(personId, body)',
			'rejectLookAlikes(personId, body)'
		]) {
			expect(source).toContain(door);
		}
	});

	it('sends the scope for the server to honour, with the faces only when it is not the tab', () => {
		expect(source).toContain("scope === 'all' ? { scope } : { scope, track_ids: [...ids] }");
	});

	it("wears the group screen's control, on the tab line", () => {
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
	it('says the one face, not every one of them, when there is one', () => {
		expect(source).toContain(
			"This clears the name from the face, and Sift won't suggest ${personName || 'that Person'} for it again"
		);
	});

	it('keeps the plural sentence for several', () => {
		expect(source).toContain(
			"This clears the name from these faces, and Sift won't suggest ${personName || 'that Person'} for them again"
		);
	});
});
