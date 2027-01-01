import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');

const SHARED: {
	rule: string;
	declarations: string[];
	selector?: RegExp;
}[] = [
	{
		rule: '.section-label',
		declarations: [
			'font: var(--text-label);',
			'text-transform: uppercase;',
			'letter-spacing: 0.06em;',
			'color: var(--sift-ink-3);'
		]
	},
	{
		rule: '.sheet .buttons',
		declarations: ['display: flex;', 'justify-content: flex-end;', 'gap: var(--space-2);'],
		selector: /(^|\s|\.)buttons$/
	}
];

function everyMarkupFile(dir: string): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(dir)) {
		if (entry === 'node_modules') continue;
		const path = join(dir, entry);
		if (statSync(path).isDirectory()) found.push(...everyMarkupFile(path));
		else if (entry.endsWith('.svelte')) found.push(path);
	}
	return found;
}

function ruleBodies(source: string): { selector: string; body: string }[] {
	const styles = source.slice(source.indexOf('<style>')).replace(/\/\*[\s\S]*?\*\//g, '');
	return [...styles.matchAll(/(?:^|\n)\t([^{};]+)\{([^}]*)\}/g)].flatMap((match) =>
		match[1].split(',').map((selector) => ({ selector: selector.trim(), body: match[2] }))
	);
}

const APP_CSS = readFileSync(join(SOURCE, 'app.css'), 'utf8');
const MEDIA_QUERY = 'prefers-reduced-motion';
const MOTION_GUARD = "[data-motion='reduce']";

function rulesOnly(source: string): string {
	return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/<!--[\s\S]*?-->/g, '');
}

const components = everyMarkupFile(SOURCE).map((path) => ({
	where: relative(SOURCE, path).split('\\').join('/'),
	source: readFileSync(path, 'utf8')
}));

describe('who decides whether the app moves', () => {
	it('has no rule anywhere that asks Windows instead of asking Sift', () => {
		const asking = [
			...components.filter((component) => rulesOnly(component.source).includes(MEDIA_QUERY)),
			...(rulesOnly(APP_CSS).includes(MEDIA_QUERY) ? [{ where: 'app.css' }] : [])
		].map((file) => file.where);

		expect(
			asking,
			"These ask the operating system directly, so Sift's own motion setting cannot overrule " +
				`them. Write the rule under ${MOTION_GUARD} instead.`
		).toEqual([]);
	});

	it('still has rules for the still mode, under the answer rather than the question', () => {
		const guarded = components.filter((component) =>
			rulesOnly(component.source).includes(MOTION_GUARD)
		);
		expect(guarded.length).toBeGreaterThan(15);
		expect(rulesOnly(APP_CSS)).toContain(MOTION_GUARD);
	});
});

describe('the shared rules are declared once', () => {
	it('surveys the interface rather than an empty tree', () => {
		expect(components.length).toBeGreaterThan(100);
		expect(APP_CSS.length).toBeGreaterThan(1000);
	});

	for (const shared of SHARED) {
		it(`${shared.rule} is written in app.css`, () => {
			const declared = APP_CSS.slice(APP_CSS.indexOf(`${shared.rule} {`));
			for (const declaration of shared.declarations) {
				expect(declared.slice(0, declared.indexOf('}'))).toContain(declaration);
			}
		});

		it(`${shared.rule} is not retyped in a component`, () => {
			const retyping = components
				.filter((component) =>
					ruleBodies(component.source).some(
						(rule) =>
							(!shared.selector || shared.selector.test(rule.selector)) &&
							shared.declarations.every((declaration) => rule.body.includes(declaration))
					)
				)
				.map((component) => component.where);

			expect(retyping).toEqual([]);
		});
	}

	it('the settings sentence is not retyped in a component', () => {
		const retyping = components
			.filter((component) =>
				ruleBodies(component.source).some(
					(rule) =>
						rule.selector.startsWith('.lede') &&
						rule.body.includes('font: var(--text-body-sm);') &&
						rule.body.includes('color: var(--sift-ink-3);')
				)
			)
			.map((component) => component.where);

		expect(retyping).toEqual([]);
	});

	it('.lede is written in app.css', () => {
		const declared = APP_CSS.slice(APP_CSS.indexOf('.lede {'));
		expect(declared.slice(0, declared.indexOf('}'))).toContain('font: var(--text-body-sm);');
		expect(declared.slice(0, declared.indexOf('}'))).toContain('color: var(--sift-ink-3);');
	});
});
