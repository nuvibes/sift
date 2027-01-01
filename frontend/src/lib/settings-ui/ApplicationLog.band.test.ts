import { describe, expect, it } from 'vitest';
import { compile } from 'svelte/compiler';

import source from './ApplicationLog.svelte?raw';
import lineSource from './LogLine.svelte?raw';

function styles(code: string, filename: string): string {
	return (compile(code, { filename, css: 'external' }).css?.code ?? '')
		.replace(/\.svelte-[a-z0-9]+/g, '')
		.replace(/\s+/g, ' ');
}

const css = `${styles(source, 'ApplicationLog.svelte')} ${styles(lineSource, 'LogLine.svelte')}`;

function rule(selector: string): string {
	const at = css.indexOf(`${selector} {`);
	expect(at, `no ${selector} rule`).toBeGreaterThan(-1);
	return css.slice(at, css.indexOf('}', at));
}

describe('the pinned day', () => {
	it('is a band of its own height, drawn over what scrolls under it', () => {
		const day = rule('.day');
		expect(day).toMatch(/position: sticky/);
		expect(day).toMatch(/min-block-size: var\(--day-band\)/);
		expect(rule('.lines')).toMatch(/--day-band: \d/);
	});

	it('leaves every line whole under it: the list snaps each line to the edge of the band', () => {
		expect(rule('.lines [data-scroll-area-viewport]')).toMatch(
			/scroll-padding-block-start: var\(--day-band\)/
		);
		expect(rule('.line')).toMatch(/scroll-snap-align: start/);
	});

	it('keeps the time, the level and the log s mark to one line each at the head of a row', () => {
		expect(rule('.when, .level, .from')).toMatch(/white-space: nowrap/);
	});

	it('sizes the time column in the line s own figures to the widest time', () => {
		const line = rule('.line');
		expect(line).toMatch(/--log-time: 14ch/);
		expect(line).toMatch(/grid-template-columns: var\(--log-time\) /);
		expect(rule('.when')).toMatch(/font-variant-numeric: tabular-nums/);
	});
});

describe('the filter', () => {
	it('stands in the toolbar beside the level, ahead of the presses, never a settings row', () => {
		const bar = source.slice(source.indexOf('<div class="doing">'));
		const level = bar.indexOf('label={COPY.level}');
		const box = bar.indexOf('<NarrowBox');
		expect(level).toBeGreaterThan(-1);
		expect(box).toBeGreaterThan(level);
		expect(bar.indexOf('{COPY.refresh}')).toBeGreaterThan(box);
		expect(source).not.toContain('<LabelledRow label={COPY.level}');
	});
});
