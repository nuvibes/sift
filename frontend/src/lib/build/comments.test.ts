import { describe, expect, it } from 'vitest';

import { commentFaults } from '../../../scripts/lib/comments.js';

const lines = (path: string, text: string) => commentFaults(path, text).map((one) => one.line);

describe('the comments gate', () => {
	it.each([
		['a.ts', 'const a = 1; // one\n'],
		['a.ts', '/** What it is. */\nexport const a = 1;\n'],
		['a.js', '/** What it is.\n * @param {string} a\n */\nexport const b = (a) => a;\n'],
		['a.css', '/* How. */\n.a {\n\tcolor: red;\n}\n'],
		['a.svelte', '<!-- What. -->\n<p>x</p>\n'],
		['a.svelte', '<script>\n</script>\n<p>{/* Why. */ 1}</p>\n'],
		['a.svelte', '<p>x</p>\n\n<style>\n\t/* How. */\n\tp {\n\t\tcolor: red;\n\t}\n</style>\n'],
		['a.ts', '// quirk: Sift waits for Safari\n'],
		['a.ts', `// quirk: ${'Safari waits '.repeat(12)}\n`]
	])('refuses a comment: %s %j', (path, text) => {
		expect(lines(path, text)).toHaveLength(1);
	});

	it.each([
		['a.ts', '// quirk: Safari fires no dragend after a drop\nconst a = 1;\n'],
		['a.ts', '// eslint-disable-next-line no-console\nconsole.log(1);\n'],
		['a.ts', "const a = '// not one';\nconst b = /\\/\\/ x/;\n"],
		['a.js', '/** @param {string} a\n * @returns {string}\n */\nexport const b = (a) => a;\n'],
		['a.svelte', '<!-- svelte-ignore a11y_no_static_element_interactions -->\n<p>x</p>\n'],
		['a.svelte', '<script>\n\t/* WHY NOT BITS-UI: the library has no mark. */\n</script>\n'],
		['a.css', ".a::before {\n\tcontent: '/* not one */';\n}\n"]
	])('keeps what something reads: %s %j', (path, text) => {
		expect(lines(path, text)).toEqual([]);
	});

	it('names the line', () => {
		expect(lines('a.ts', 'const a = 1;\n\n// why\nconst b = 2; // and how\n')).toEqual([3, 4]);
	});
});
