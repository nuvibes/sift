/* The sentence over People Sift can recognize says who is on the list. */
import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

import { COPY } from './Faces.search';

it('says a person with starter pictures is on the list, as the list shows', () => {
	const pane = readFileSync('src/lib/settings-ui/FacesLists.svelte', 'utf8');
	expect(pane).toMatch(/\{ id: 'starters', label: 'Starters'/);
	expect(COPY.lists.people.help).toContain('recognize from faces or starter pictures');
	expect(COPY.lists.people.help).not.toContain('A person with none');
});

it('says the count holds the faces Sift recognized by itself beside the ones a person gave', () => {
	const said = COPY.lists.learnedFrom;
	expect(said).toMatch(/^Faces learned from is how many faces teach Sift to recognize someone/);
	expect(said).toContain(
		'faces you named, faces you imported and faces Sift recognized most surely'
	);
	expect(said).not.toMatch(/aren't counted|confirmed/i);
});
