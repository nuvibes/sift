/** What the unseen-name gate refuses, driven with components written for the purpose. */

import { describe, expect, it } from 'vitest';

import { unseenRulesIn } from '../../../scripts/lib/unseen-name.js';

const dressed = (css: string) =>
	`<a class="unseen" href="/">and 2 more</a>\n<style>\n${css}\n</style>`;

describe('the unseen-name gate', () => {
	it.each([
		['a rule of its own', '.unseen {\n\tcolor: red;\n}'],
		['a rule under a parent', '.answers .unseen { color: red; }'],
		['a rule on an element', 'a.unseen:hover { color: red; }'],
		['a rule among others', '.more, .unseen { color: red; }'],
		['a global rule', '.answers :global(.unseen) { color: red; }']
	])('refuses %s', (_name, css) => {
		expect(unseenRulesIn(dressed(css))).toEqual([3]);
	});

	it.each([
		['the class worn with no rule for it', dressed('.more { color: red; }')],
		['a longer name', dressed('.unseen-row { color: red; }')],
		['a comment that names it', dressed('/* `.unseen` hides this. */')],
		['a value in the script', '<script>\n\tconst one = row.unseen;\n</script>\n<p>{one}</p>']
	])('lets %s through', (_name, text) => {
		expect(unseenRulesIn(text)).toEqual([]);
	});
});
