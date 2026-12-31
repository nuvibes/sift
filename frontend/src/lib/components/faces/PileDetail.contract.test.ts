/*
 * The group's control belongs on the group's row, above its faces, not at the end of the tabs' row.
 * Read from the source: jsdom lays nothing out.
 */
import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

const source = readFileSync('src/lib/components/faces/PileDetail.svelte', 'utf8');

describe("the group's one control sits with the faces", () => {
	it('is on the row that carries the count', () => {
		const bar = source.slice(
			source.indexOf('<div class="bar">'),
			source.indexOf('<ul class="faces"')
		);
		expect(bar, 'the control is not on the group\u2019s own row').toContain('<SplitButton');
		expect(bar).toContain('Add as Person');
	});

	it('is not in the band the tabs are in', () => {
		// `OrganizeHeader` is handed nothing but the tab a group belongs to.
		expect(source).toContain('<OrganizeHeader queue="faces-to-name" here="A group of faces">');
		expect(source, 'a control is back in the header band').not.toContain('{#snippet controls()}');
	});
});

describe('a discarded group has its own way back out', () => {
	it('draws Restore on the group row when the group is discarded', () => {
		const bar = source.slice(
			source.indexOf('<div class="bar">'),
			source.indexOf('<ul class="faces"')
		);
		const discarded = bar.slice(bar.indexOf("{:else if status === 'ignored'}"));
		expect(bar, 'no branch for a discarded group').toContain("{:else if status === 'ignored'}");
		expect(discarded).toContain('onclick={() => void bringBack()}');
		expect(discarded).toMatch(/>\s*Restore\s*<\/Button>/);
	});
});
