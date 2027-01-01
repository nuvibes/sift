import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

const THE_PAGER = 'lib/components/common/Pager.svelte';

function everyComponent(dir: string): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(dir)) {
		if (entry === 'node_modules' || entry === '.svelte-kit') continue;
		const path = join(dir, entry);
		if (statSync(path).isDirectory()) found.push(...everyComponent(path));
		else if (entry.endsWith('.svelte')) found.push(path);
	}
	return found;
}

function scriptOf(source: string): string {
	const block = /<script[^>]*>([\s\S]*?)<\/script>/.exec(source);
	return block ? block[1] : '';
}

const files = everyComponent(SOURCE)
	.map((path) => ({
		where: relative(SOURCE, path).split('\\').join('/'),
		source: readFileSync(path, 'utf8')
	}))
	.filter((file) => file.where !== THE_PAGER);

const TAKES_IT = /\bonpaging\??\s*:|,\s*onpaging\b|\{\s*onpaging\b/;

const takers = files.filter((file) => TAKES_IT.test(scriptOf(file.source)));

describe('a panel that publishes a pager takes it back down', () => {
	it('found the panels that take the prop', () => {
		expect(takers.length, 'no component takes onpaging, which cannot be right').toBeGreaterThan(8);
	});

	it.each(takers.map((file) => file.where))(
		'%s either withdraws its pager or hands the prop to a child',
		(where) => {
			const file = takers.find((one) => one.where === where)!;
			const script = scriptOf(file.source);
			if (/\{onpaging\}/.test(file.source.replace(script, ''))) return;

			expect(
				/onpaging\?\.\(\s*null\s*\)/.test(script),
				`${where} publishes a pager to the frame's foot and never takes it back. The band ` +
					`stays under the NEXT screen, counting a list that is not on it, with arrows that ` +
					`turn its pages. Add \`onDestroy(() => onpaging?.(null))\`.`
			).toBe(true);
		}
	);

	it('holds the publish and the withdrawal together', () => {
		const withdrawsWithoutPublishing = takers
			.filter((file) => /onpaging\?\.\(\s*null\s*\)/.test(scriptOf(file.source)))
			.filter((file) => !/onpaging\?\.\((?!\s*null)/.test(scriptOf(file.source)))
			.map((file) => file.where);

		expect(withdrawsWithoutPublishing).toEqual([]);
	});
});
