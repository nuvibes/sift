/* One press height whatever the tone: a tone is colour, never a box. jsdom lays nothing out, so
 * the stylesheet is read for the geometry and the mounted press for the size it was given. */
import { afterEach, describe, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import Button from './Button.svelte';
import source from './Button.svelte?raw';
import splitSource from './SplitButton.svelte?raw';

const STYLE = source.slice(source.indexOf('<style>'));

/** Every rule whose selector starts with one tone's class, whole. */
function toneRules(tone: string): string[] {
	const found: string[] = [];
	const rule = /\n\t([^{}\n]+)\{([^}]*)\}/g;
	for (const match of STYLE.matchAll(rule)) {
		const selectors = match[1].split(',').map((one) => one.trim());
		if (selectors.some((one) => new RegExp(`^\\.${tone}(?![\\w-])`).test(one))) {
			found.push(match[2]);
		}
	}
	return found;
}

/** A property that moves the box rather than paints it. */
const GEOMETRY =
	/^\s*(padding|margin|(min-|max-)?(block|inline)-size|height|width|font|line-height|display|border(-width|-style)?|gap|aspect-ratio)\s*:/m;

/** The tones that are a box; `quiet` and `link` are words laid in a line of text. */
const BOX_TONES = ['primary', 'secondary', 'ghost', 'danger', 'danger-quiet', 'danger-ghost'];

describe('a tone', () => {
	it.each(BOX_TONES)('%s paints and never moves the box', (tone) => {
		const rules = toneRules(tone);
		expect(rules.length, `no rule for .${tone}`).toBeGreaterThan(0);
		for (const body of rules) expect(body, `.${tone} changes the box`).not.toMatch(GEOMETRY);
	});

	it('leaves the height, the padding and the face to the size alone', () => {
		const medium = /\n\t\.medium \{([^}]*)\}/.exec(STYLE)?.[1] ?? '';
		expect(medium).toContain('min-block-size: var(--control-height);');
		expect(medium).toContain('padding: 0 var(--space-4);');
	});
});

describe('the icon-only press', () => {
	it('is a square of the one height', () => {
		const rule = /\n\t\.btn\.icon-only\.medium \{([^}]*)\}/.exec(STYLE)?.[1] ?? '';
		expect(rule).toContain('inline-size: var(--control-height);');
		expect(rule).toContain('block-size: var(--control-height);');
		expect(/\n\t\.btn\.icon-only \{([^}]*)\}/.exec(STYLE)?.[1]).toContain('aspect-ratio: 1;');
	});
});

describe('the split press', () => {
	it('stands its two halves at one height and names no size of its own', () => {
		const split = /\n\t\.split \{([^}]*)\}/.exec(splitSource)?.[1] ?? '';
		expect(split).toContain('align-items: stretch;');
		expect(splitSource).not.toMatch(/\{size\}|size=/);
	});
});

describe('the size a press is drawn at', () => {
	let drawn: ReturnType<typeof mount> | undefined;

	afterEach(() => {
		if (drawn) unmount(drawn);
		drawn = undefined;
		document.body.innerHTML = '';
	});

	it('is the one height even where a caller asks for the small one', () => {
		const host = document.createElement('div');
		document.body.append(host);
		const children = createRawSnippet(() => ({ render: () => '<span>Go</span>' }));
		drawn = mount(Button, {
			target: host,
			props: { size: 'small', children } as unknown as { children: typeof children }
		});
		flushSync();
		const button = host.querySelector('button');
		expect(button?.classList.contains('medium')).toBe(true);
		expect(button?.classList.contains('small')).toBe(false);
	});
});
