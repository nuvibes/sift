/* A housekeeping row's last run stands where a pass draws its progress. */
import { compile } from 'svelte/compiler';
import { expect, it } from 'vitest';

import source from './JobsScreen.svelte?raw';
import summary from './ActivitySummary.svelte?raw';

it("starts a chore's last run under its heading, as every column does", () => {
	const css = compile(summary, { filename: 'ActivitySummary.svelte', css: 'external' })
		.css!.code.replace(/\/\*[\s\S]*?\*\//g, '')
		.replace(/\.svelte-[\w-]+/g, '');
	const rule = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].find(
		(one) => one[1].trim() === '.pass-last'
	);
	expect(rule?.[2]).toContain('display: block');
	expect(rule?.[2]).not.toContain('text-align');
	expect(summary).toContain(
		'cells={{ name: headTask, bar: headLast, left: headLeft, status: headStatus }}'
	);
});

/* A failed run's phrase sends the reader to the failed ones in the list. */
it('brings the failed list into view only once it has landed and drawn', () => {
	const at = source.indexOf('function showFailed()');
	const body = source.slice(at, source.indexOf('\n\t}', at));
	const landed = body.indexOf("await queue.setFilter('failed')");
	const drawn = body.indexOf('await tick()');
	const scrolled = body.indexOf('scrollIntoView');
	expect(landed).toBeGreaterThan(-1);
	expect(drawn).toBeGreaterThan(landed);
	expect(scrolled).toBeGreaterThan(drawn);
});

/* What moves by itself is marked, so the visual comparison covers it and holds its room. */
it.each(['pass-count', 'pass-last', 'pass-eta', 'pass-pace', 'now-cell'])(
	'marks every %s as live',
	(name) => {
		const drawn = [...summary.matchAll(new RegExp(`<span class="${name}"([^>]*)>`, 'g'))];
		expect(drawn.length).toBeGreaterThan(0);
		expect(drawn.filter((one) => !one[1].includes('data-live'))).toEqual([]);
	}
);
