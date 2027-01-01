import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync } from 'node:fs';

interface Owner {
	pane: string;
	task: string;
	block: string;
	section: string;
}

const OWNERS: Owner[] = [
	{ pane: 'Music', task: 'music', block: 'music.fingerprints', section: 'music' },
	{ pane: 'Music', task: 'music-lookup', block: 'music.acoustid-when', section: 'music' }
];

function markupOf(pane: string): string {
	const source = readFileSync(`src/lib/settings-ui/${pane}.svelte`, 'utf8');
	return source.slice(source.indexOf('</script>')).replace(/<!--[\s\S]*?-->/g, '');
}

describe.each(OWNERS)('$pane', ({ pane, task, block, section }) => {
	it(`draws the ${task} task's row inside the block a search result names`, () => {
		const markup = markupOf(pane);
		const at = markup.indexOf(`id="${block}"`);
		expect(at, `no block with id "${block}"`).toBeGreaterThan(-1);
		const inside = markup.slice(at, markup.indexOf('</SettingGroup>', at));
		expect(inside, 'the row is not in the block').toContain(`<TaskWhen task="${task}"`);
		expect(inside).toMatch(new RegExp(`<TaskWhen task="${task}" label=\\{COPY\\.`));
	});

	it('declares that block in its copy module, on its own section', () => {
		const declared = readFileSync(`src/lib/settings-ui/${pane}.search.ts`, 'utf8');
		const at = declared.indexOf(`key: '${block}',`);
		expect(at, `no search entry names "${block}"`).toBeGreaterThan(-1);
		const entry = declared.slice(at, declared.indexOf('}', at));
		expect(entry).toContain(`section: '${section}',`);
	});
});

const UNSHOWN = ['quarantine-prune', 'search-records-prune', 'update-check'];

it('draws no row for upkeep nobody times, on any pane', () => {
	const panes = readdirSync('src/lib/settings-ui').filter((name) => name.endsWith('.svelte'));
	const drawn = panes.flatMap((pane) =>
		UNSHOWN.filter((task) =>
			markupOf(pane.replace(/\.svelte$/, '')).includes(`task="${task}"`)
		).map((task) => `${pane}: ${task}`)
	);
	expect(drawn).toEqual([]);
});

it('is told by no pane that its task is paused: the row reads the task', () => {
	const told = readdirSync('src/lib/settings-ui')
		.filter((name) => name.endsWith('.svelte'))
		.filter((name) =>
			(markupOf(name.replace(/\.svelte$/, '')).match(/<TaskWhen\b[\s\S]*?\/>/g) ?? []).some((tag) =>
				/\bpaused\b/.test(tag)
			)
		);
	expect(told).toEqual([]);
});
