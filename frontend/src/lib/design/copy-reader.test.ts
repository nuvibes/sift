// SPDX-License-Identifier: AGPL-3.0-or-later
// The shapes the copy reader finds words in when their position says nothing (`copy-shape.js`), and
// the files outside the client it reads (`copy-shell.js`).

import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import { copyIn } from '../../../scripts/lib/copy.js';
import { shellFiles } from '../../../scripts/lib/copy-shell.js';
import { offences } from '../../../scripts/lib/vocabulary.js';

const read = (source: string, where = 'lib/x.ts') =>
	copyIn(source, where).map((one: { text: string }) => one.text);

describe('words told by their shape', () => {
	it('reads a label of one word, and not a stored value or a header', () => {
		expect(read(`const KINDS = { a: 'Faces', b: 'Auto-enrich' };`)).toEqual([
			'Faces',
			'Auto-enrich'
		]);
		expect(read(`const row = { mode: 'Tonight', wire: 'Site' };`)).toEqual([]);
		expect(read(`const FIELD_HEADER = 'Accept';`)).toEqual([]);
	});

	it('reads a label under a name that is an address as often, by its capital', () => {
		expect(read(`const row = { name: 'Length', value: 'Unknown' };`)).toEqual([
			'Length',
			'Unknown'
		]);
		expect(read(`const row = { value: 'most_viewed', section: 'performance' };`)).toEqual([]);
	});

	it('reads a noun with its article, and lower-case words no style holds', () => {
		expect(read(`const WHAT = { box: 'a stash-box', none: 'not yet shared' };`)).toEqual([
			'a stash-box',
			'not yet shared'
		]);
		expect(read(`const rowClass = 'row wide open';`)).toEqual([]);
	});

	it('reads a template that puts a word beside a value, and not a path or a style', () => {
		expect(read('const said = `${n} files`;')).toEqual(['  files']);
		expect(read('const said = `New ${noun}`;')).toEqual(['New  ']);
		expect(read('const at = `/files/${id}`;')).toEqual([]);
		expect(read('const size = `${wide}px ${tall}px`;')).toEqual([]);
	});

	it("reads both forms of a word a count chooses, and never a chart's on and off", () => {
		expect(read(`const w = n === 1 ? 'file' : 'files';`)).toEqual(['file', 'files']);
		expect(read(`const w = n === 1 ? 'on' : 'off';`)).toEqual([]);
		expect(read(`const w = kind === 'all' ? 'file' : 'files';`)).toEqual([]);
	});

	it('never reads a dashed code as words', () => {
		expect(read(`log({ why: 'no-fresh-password' }); const why = 'no-fresh-password';`)).toEqual([]);
	});

	it("reads what a rune is given by its variable's name", () => {
		expect(read(`const heading = $derived(busy ? 'busy' : 'idle');`)).toEqual(['busy', 'idle']);
		expect(read(`const mode = $derived(busy ? 'busy' : 'idle');`)).toEqual([]);
	});

	it('reads a name as what its thing is called, and not as a key, a glyph or a stored value', () => {
		expect(read(`const STEPS = [{ upTo: 60, name: 'minute' }, { name: 'PIN' }];`)).toEqual([
			'minute',
			'PIN'
		]);
		expect(read(`const BANDS = [{ name: 'cleanup', label: 'Tidying up' }];`)).toEqual([
			'Tidying up'
		]);
		expect(read(`const MARK = { done: { name: 'pause', filled: true } };`)).toEqual([]);
		expect(read(`const design = { name: 'ActionBar', basis: 'own' };`)).toEqual([]);
		expect(read(`jar.get({ url, name: 'sift_device' });`)).toEqual([]);
	});

	it('reads a word added to a list by the name of the list, or of what returns the list', () => {
		const built = (name: string, handed: string) =>
			read(`function ${name}() { const out = []; if (a) out.push('sent'); return ${handed}; }`);
		expect(built('filedWords', `out.join(', ')`)).toEqual(['sent']);
		expect(built('filedWords', 'out')).toEqual(['sent']);
		expect(built('filedWords', 'other')).toEqual([]);
		expect(built('turnSteps', 'out')).toEqual([]);
		expect(read(`const reasons = []; reasons.unshift('sent');`)).toEqual(['sent']);
		expect(read(`const keys = []; keys.push('sent');`)).toEqual([]);
	});

	it('reads a word added to a list inside a loop, by the function that hands the list on', () => {
		const looped = `function filedWords(all) {
	const out = [];
	all.forEach((one) => { out.push('sent'); });
	const seen = () => { return out; };
	return out.join(', ');
}`;
		expect(read(looped)).toEqual(['sent']);
	});

	it('reads the words of a snippet call, a constant and a rune in the markup', () => {
		const svelte = `<script lang="ts">
	const said = $derived(busy ? 'Reading the folder' : 'Nothing to read');
</script>
{#if open}
	{@const heading = 'Earlier faces'}
	{@render arrow('Later faces')}
{/if}`;
		expect(read(svelte, 'lib/X.svelte').sort()).toEqual([
			'Earlier faces',
			'Later faces',
			'Nothing to read',
			'Reading the folder'
		]);
	});
});

describe('the words outside the client', () => {
	it("reads the installer's pages, and not its commands or comments", () => {
		const script = `; A comment "with words in it"
!define MUI_FINISHPAGE_RUN_TEXT "Open Sift now"
!define MUI_DIRECTORYPAGE_TEXT_DESTINATION "Folder"
	\${NSD_CreateLabel} 0 0 100% 24u "Your library stays in:$\\r$\\n$siftDataDir"
	ReadRegStr $0 HKCU "Software\\Sift" "InstallLocation"`;
		expect(read(script, 'desktop/installer/installer.nsh')).toEqual([
			'Open Sift now',
			'Folder',
			'Your library stays in:'
		]);
	});

	it("reads a manifest's names and descriptions, and not a package's identifier", () => {
		expect(
			read('{\n"name": "sift-desktop",\n"description": "The app."\n}', 'desktop/package.json')
		).toEqual(['The app.']);
	});

	it('finds every one of those files, with words in each', async () => {
		const files = await shellFiles();
		const named = files.map((one: { where: string }) => one.where);
		expect(named).toContain('desktop/src/main.ts');
		for (const where of [
			'desktop/installer/installer.nsh',
			'desktop/package.json',
			'frontend/static/manifest.webmanifest'
		]) {
			const file = files.find((one: { where: string }) => one.where === where);
			expect(read(readFileSync(file!.path, 'utf8'), where).length, where).toBeGreaterThan(0);
		}
	});
});

describe('a label argued for on one screen', () => {
	it('is right there, whole, and refused in a longer label and on every other screen', () => {
		const users = 'lib/settings-ui/Users.search.ts';
		expect(offences('wrong_words', 'Remove', users)).toEqual([]);
		expect(offences('wrong_words', 'Remove this guest', users)).toHaveLength(1);
		expect(offences('wrong_words', 'Remove', 'lib/settings-ui/Maintenance.search.ts')).toHaveLength(
			1
		);
	});
});
