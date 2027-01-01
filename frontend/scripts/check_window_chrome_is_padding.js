#!/usr/bin/env node

import { readFile } from 'node:fs/promises';

import { everyFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const MARGIN_WITH_CHROME =
	/(^|[\s;{])(margin(?:-[a-z-]+)?)\s*:\s*[^;}]*var\(\s*--window-chrome\s*\)[^;}]*/g;

const stripComments = (text) => withoutComments(text, { line: false });

const RULE = /[^{}]*\{([^{}]*)\}/g;

const CLEARS = /padding(?:-block-start|-top)\s*:\s*[^;}]*var\(\s*--window-chrome\s*\)/;

const PADDING_SHORTHAND = /(^|[\s;{])padding\s*:/;

const offences = [];
const overwritten = [];
let looked = 0;

for (const file of await everyFile(SOURCE, ['.svelte', '.css'])) {
	const raw = await readFile(file, 'utf8');
	if (!raw.includes('--window-chrome')) continue;
	const text = stripComments(raw);
	if (!text.includes('--window-chrome')) continue;
	looked += 1;
	for (const found of text.matchAll(MARGIN_WITH_CHROME)) {
		const line = text.slice(0, found.index).split('\n').length;
		offences.push(`${fromSource(file)}:${line}  ${found[0].trim()}`);
	}
	for (const rule of text.matchAll(RULE)) {
		const body = rule[1];
		const clearing = body.match(CLEARS);
		if (!clearing) continue;
		if (!PADDING_SHORTHAND.test(body.slice(clearing.index + clearing[0].length))) continue;
		const line = text.slice(0, rule.index).split('\n').length;
		overwritten.push(`${fromSource(file)}:${line}  ${clearing[0].trim()}`);
	}
}

if (offences.length > 0) {
	console.error(
		'\nThe window title strip is cleared with a MARGIN here, and a margin collapses.\n\n' +
			offences.map((one) => `  ${one}`).join('\n') +
			'\n\nA top margin on a child of `body` collapses through it: `body` moves down by the ' +
			'strip\nheight and stays a full window tall, so the document scrolls by exactly that much ' +
			'and\ngrows a scrollbar. `WindowBar` is fixed with `inset-inline: 0`, which then resolves ' +
			'to the\nviewport minus the scrollbar, and its hairline stops short of the right edge.\n\n' +
			'Write it as padding instead, with the full window height:\n\n' +
			'    padding-block-start: var(--window-chrome);\n' +
			'    min-height: 100dvh;\n\n' +
			'This is invisible in a browser, where `--window-chrome` is 0px.\n'
	);
	process.exit(1);
}

if (overwritten.length > 0) {
	console.error(
		'\nThe window title strip is cleared here and then OVERWRITTEN in the same rule.\n\n' +
			overwritten.map((one) => `  ${one}`).join('\n') +
			'\n\nA `padding` shorthand writes every side, so a `padding: ...` after the clearing puts ' +
			'the\ntop back to whatever it names and the screen starts behind the strip. Invisible in a ' +
			'browser,\nwhere `--window-chrome` is `0px` and the two values are the same number.\n\n' +
			'Put the shorthand FIRST and fold the strip into what follows it:\n\n' +
			'    padding: var(--space-4);\n' +
			'    padding-block-start: calc(var(--window-chrome) + var(--space-4));\n'
	);
	process.exit(1);
}

console.log(
	`window-chrome: ${looked} file(s) clear the title strip; none with a margin, none overwritten`
);
