import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

const read = (name: string) => readFileSync(`src/lib/components/organize/${name}.svelte`, 'utf8');

describe('each tab asks the one door for its own tier', () => {
	it('asks for the people Sift is proposing, the cards of groups and the pairs beside them', () => {
		const source = read('SuggestionsPanel');
		expect(source).toContain("const TIERS: readonly ToCheckKind[] = ['person', 'may_be', 'pair'];");
		expect(source).toContain("toCheck(query, 'waiting', TIERS, asked)");
	});

	it('asks for the groups, or for the ones put aside, off the address it is drawn at', () => {
		const source = read('FaceGroupsPanel');
		expect(source).toContain("show === 'discarded'");
		expect(source).toContain("aside ? undefined : 'group'");
	});
});

describe('a suggestion is answered yes or no', () => {
	const source = read('SuggestionsPanel');

	it('leads with the word that answers the question', () => {
		expect(source).toContain("'Yes'");
		expect(source).not.toContain('Answer ${');
	});

	it('carries the refusal beside it, and writes it in one press', () => {
		expect(source).toContain("label: 'No'");
		expect(source).toContain('refuse(person)');
		expect(source).toContain('No, one at a time');
		expect(source).toContain('goto(reviewHref(person))');
	});

	it('refuses them the way it agrees: asked of the person, never of a list', () => {
		expect(source).toContain('rejectLookAlikes(person.id)');
		expect(source).toContain('confirmLookAlikes(person.id)');
	});

	it('offers Undo on the receipt any of the five presses wrote', () => {
		expect(source.match(/decided\(/g)?.length).toBe(5);
		expect(source.match(/answer\.decision_id \?\? null/g)?.length).toBe(5);
	});
});

describe('what was discarded is a chip rather than a dropdown', () => {
	it('draws no Select anywhere on the faces tabs', () => {
		for (const name of ['SuggestionsPanel', 'FaceGroupsPanel']) {
			expect(read(name)).not.toContain('<Select');
		}
	});
});

describe('every card on the wall is the same size', () => {
	it('reserves the same number of crop cells on all three faces walls', () => {
		for (const name of ['SuggestionsPanel', 'IdentifiedPanel']) {
			expect(read(name)).toContain('most={CROPS_ON_A_CARD}');
		}
		expect(readFileSync('src/lib/components/faces/FaceGroups.svelte', 'utf8')).toContain(
			'most={CROPS_ON_A_CARD}'
		);
	});
});

describe('a detail opened from a tab knows which tab it was', () => {
	it("names the tab in the person's address", () => {
		expect(read('SuggestionsPanel')).toContain('&via=faces');
	});
});
