/* Every one-line box answers Enter: inside a sheet (`Modal`, `ConfirmDialog`) or a form it does
 * without asking, and anywhere else a screen hands it the press beside it (`onEnter`) or answers
 * the key itself. Static: it reads the source, so a new box with no Enter fails here. */

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

/** A one-line box: the primitives that draw one, or a bare text input. NumberInput commits on
 *  Enter itself and is not one of them. */
const ONE_LINE =
	/<(TextInput|PasswordInput)\b|<input\b(?![^>]*type="(checkbox|radio|file|range|color|hidden)")/;

/** Where Enter is already answered: a sheet, a form, a press handed over, or the key read. */
const ANSWERED =
	/<(Modal|ConfirmDialog|form|FormCard)\b|\bonEnter\(|['"]Enter['"]|onsubmit|onchange=\{/;

/** Boxes with nothing to press: what is typed acts as it is typed. Named, so a new one is a
 *  decision. */
const NOTHING_TO_PRESS: Record<string, string> = {
	'lib/components/shell/ClauseEditor.svelte': 'narrows the list as it is typed'
};

function everySvelteFile(dir: string): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(dir)) {
		const path = join(dir, entry);
		if (statSync(path).isDirectory()) found.push(...everySvelteFile(path));
		else if (entry.endsWith('.svelte') && !entry.endsWith('.test.svelte')) found.push(path);
	}
	return found;
}

/** The screens that draw a one-line box and answer Enter nowhere in the file. */
function unanswered(): string[] {
	return everySvelteFile(SOURCE)
		.map((path) => [relative(SOURCE, path).replaceAll('\\', '/'), readFileSync(path, 'utf8')])
		.filter(
			([name]) => !name.startsWith('lib/components/common/') && !name.startsWith('routes/design')
		)
		.filter(
			([name, text]) => ONE_LINE.test(text) && !ANSWERED.test(text) && !(name in NOTHING_TO_PRESS)
		)
		.map(([name]) => name);
}

describe('a one-line box', () => {
	it('answers Enter on every screen', () => {
		expect(unanswered()).toEqual([]);
	});

	it('is caught where it does not', () => {
		const box = '<TextInput bind:value={name} />\n<Button onclick={save}>Save</Button>';
		expect(ONE_LINE.test(box) && !ANSWERED.test(box)).toBe(true);
		expect(ANSWERED.test(box.replace('/>', 'onkeydown={onEnter(save)} />'))).toBe(true);
	});
});
