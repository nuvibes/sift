import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const source = ['AssetView.svelte', 'FileBandRows.svelte', 'FileRecordPanel.svelte']
	.map((file) => readFileSync(resolve(`src/lib/components/${file}`), 'utf8'))
	.join('\n');

const drawn = source.replace(/<!--[\s\S]*?-->/g, '');

describe('what stands under the picture', () => {
	it('draws who is in the file before what looks like it', () => {
		const faces = drawn.indexOf('<FacesInThis');
		const alike = drawn.indexOf('<LooksLikeThis');
		expect(faces).toBeGreaterThan(-1);
		expect(alike).toBeGreaterThan(-1);
		expect(drawn.indexOf('<FacesInThis', faces + 1)).toBe(-1);
		expect(drawn.indexOf('<LooksLikeThis', alike + 1)).toBe(-1);
		expect(faces).toBeLessThan(alike);
	});

	it('heads the record the way the strips head theirs: outside its panel, at one level', () => {
		const block = drawn.indexOf('summary="File info"');
		const panel = drawn.indexOf('<Panel', block);
		expect(block).toBeGreaterThan(-1);
		expect(drawn.lastIndexOf('<Fold', block)).toBeGreaterThan(drawn.lastIndexOf('</Fold>', block));
		expect(block).toBeLessThan(panel);
	});

	it('folds every section under the picture through the one Fold, each remembered', () => {
		const read = (file: string) =>
			readFileSync(resolve(`src/lib/components/${file}`), 'utf8').replace(/<!--[\s\S]*?-->/g, '');
		const folds = [drawn, read('FacesInThis.svelte'), read('LooksLikeThis.svelte')]
			.flatMap((text) => [...text.matchAll(/<Fold\s([^>]*?)>/g)].map((one) => one[1]))
			.filter((attributes) => /\bsection\b/.test(attributes));
		const named = (attributes: string) => /summary="([^"]+)"/.exec(attributes)?.[1];
		const kept = (attributes: string) => /remember="([^"]+)"/.exec(attributes)?.[1];
		expect(folds.map(named)).toEqual([
			'Enrichment',
			'File info',
			'Who is in this file',
			'Similar to this'
		]);
		const keys = folds.map(kept);
		expect(keys.every((key) => key !== undefined)).toBe(true);
		expect(new Set(keys).size).toBe(keys.length);
		expect(drawn).not.toContain('About this file');
	});

	it('keeps the faces strip able to move the playhead', () => {
		const faces = drawn.slice(
			drawn.indexOf('<FacesInThis'),
			drawn.indexOf('/>', drawn.indexOf('<FacesInThis'))
		);
		expect(faces).toContain('onseek=');
	});

	it('draws no chip for what a watermark read: that is a line in the History', () => {
		expect(drawn).not.toContain('WatermarkMark');
		expect(source).not.toContain("from '$lib/components/entity/WatermarkMark.svelte'");
		expect(drawn).toContain('<AssetNamed');
	});

	it('draws Trim, Create GIF and Compress from the one table the wall reads', () => {
		const own = source.slice(source.indexOf('function ownVerbs('));
		const body = own.slice(0, own.indexOf('\n\t}\n'));
		for (const id of ['edit', 'gif', 'compress']) expect(body).not.toContain(`id: '${id}'`);
		expect(source).toMatch(
			/all\.filter\(\(one\) => \['edit', 'gif', 'compress'\]\.includes\(one\.id\)\)/
		);
	});
});
