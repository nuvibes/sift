import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const WALLS = [
	{ route: 'people', kind: 'person' },
	{ route: 'sites', kind: 'site' },
	{ route: 'tags', kind: 'tag' },
	{ route: 'collections', kind: 'collection' },
	{ route: 'photo-sets', kind: 'photo_set' }
] as const;

const LOCAL_SHEETS = [
	'ConfirmDialog',
	'ShareDialog',
	'HiddenDialog',
	'MergeEntities',
	'PickDialog'
];

const LOCAL_WRITES = ['tagMany', 'tagPickerFor', 'setHidden', 'setKeptLocal', 'enrichMany'];

function source(route: string): string {
	return readFileSync(`src/routes/${route}/+page.svelte`, 'utf8');
}

function imported(text: string): string[] {
	const words: string[] = [];
	for (const match of text.matchAll(/import\s+(?:type\s+)?([\s\S]*?)\s+from\s+'[^']+'/g)) {
		words.push(
			...match[1]
				.replace(/[{}]/g, ' ')
				.split(/[\s,]+/)
				.filter(Boolean)
		);
	}
	return words;
}

describe.each(WALLS.map(({ route, kind }) => [route, kind]))('the %s wall', (route, kind) => {
	const text = source(route);

	it('builds the registry for its own kind', () => {
		expect(text).toMatch(new RegExp(`new WallVerbs\\(\\{\\s*kind: \\(\\) => '${kind}'`));
	});

	it('hands the registry-s handlers to the card menu AND the selection bar, and nothing else', () => {
		const handed = [...text.matchAll(/\bhandlers(?:=\{|:\s*)([\w.]+)/g)].map((m) => m[1]);
		expect(handed.length).toBeGreaterThanOrEqual(2);
		expect(new Set(handed)).toEqual(new Set(['verbs.handlers']));
		expect(text).toMatch(/<EntitySelectionBar[\s\S]*?handlers=\{verbs\.handlers\}/);
		expect(text).toMatch(/entityVerbs\(\{[\s\S]*?handlers: verbs\.handlers/);
	});

	it('draws the registry-s sheets once, and imports none of its own', () => {
		expect(text.split('<EntityWallFlows {verbs} />').length - 1).toBe(1);
		const words = imported(text);
		for (const sheet of LOCAL_SHEETS) expect(words, sheet).not.toContain(sheet);
		for (const write of LOCAL_WRITES) expect(words, write).not.toContain(write);
	});

	it('offers Pin, because a pin reorders this very wall', () => {
		expect(text).toMatch(/\bpins: true\b/);
		expect(text).toMatch(/pinned=\{verbs\.allPinned\(pickedIds\)\}/);
	});

	it('opens the card-s sharing and Hidden marks through the registry', () => {
		expect(text).toMatch(/onsharing=\{[^}]*verbs\.askToShare\(\[/);
		expect(text).toMatch(/onhidden=\{\(\) => verbs\.askAboutHidden\(/);
	});

	it('takes the menu-s tag list from the registry, where the kind can carry a tag', () => {
		const lists = [...text.matchAll(/tagPick(?::|\s*\?)\s*([\w.]+)/g)].map((m) => m[1]);
		for (const list of lists) expect(list).toBe('verbs.tagPick');
	});
});

describe('the wall on an entity-s tabs', () => {
	const text = readFileSync('src/lib/components/entity/RelatedWall.svelte', 'utf8');

	it('pins through the registry, with no pin of its own', () => {
		expect(text).toMatch(/get pins\(\)/);
		expect(imported(text)).not.toContain('pinAll');
		const handed = [...text.matchAll(/\bhandlers(?:=\{|:\s*)([\w.]+)/g)].map((m) => m[1]);
		expect(new Set(handed)).toEqual(new Set(['verbs.handlers']));
	});

	it('opens the card-s sharing and Hidden marks through the registry', () => {
		expect(text).toMatch(/onsharing=\{[^}]*verbs\.askToShare\(\[/);
		expect(text).toMatch(/onhidden=\{[^}]*verbs\.askAboutHidden\(/);
		expect(text).toMatch(/showingHidden: verbs\.allHidden\(/);
	});
});

describe('the sheets the registry draws for all six walls', () => {
	const flows = readFileSync('src/lib/components/entity/EntityWallFlows.svelte', 'utf8');

	it('include the Hidden panel, so no wall draws its own', () => {
		expect(flows).toContain(
			'<HiddenDialog bind:open={verbs.hiddenOpen} target={verbs.hiddenAbout} />'
		);
	});

	it('let the picks go when a share is applied or a merge lands', () => {
		expect(flows).toContain('onapplied={() => verbs.applied()}');
		expect(flows).toMatch(/onmerged=\{\(\) => \{[\s\S]*?verbs\.applied\(\);/);
	});

	it('stop the rename box where the kind-s route stops', () => {
		expect(flows).toContain('maxlength={verbs.facts.nameLimit}');
	});
});
