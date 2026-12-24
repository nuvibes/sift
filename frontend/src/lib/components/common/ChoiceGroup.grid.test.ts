/* No card stands on a row of its own: four are one row or two of two, six are three to a row. */
import { expect, it } from 'vitest';
import { compile } from 'svelte/compiler';
import source from './ChoiceGroup.svelte?raw';
import card from './ChoiceCard.svelte?raw';

const css = compile(source, { filename: 'ChoiceGroup.svelte', css: 'external' }).css?.code ?? '';

const track = (cards: number) =>
	new RegExp(`:nth-child\\(${cards}\\):last-child\\) \\{\\s*grid-template-columns: ([^;]+);`)
		.exec(css)?.[1]
		.replace(/\s+/g, ' ');

it('keeps a track of four cards no narrower than half the row, until the row is 72rem', () => {
	expect(track(4)).toContain('max(220px, min(50% - var(--space-3), (72rem - 100%) * 100))');
});

it('keeps a track of six cards no narrower than a third of the row', () => {
	expect(track(6)).toContain('max(220px, 100% / 3 - var(--space-3))');
});

it('stands every card name at the same height across a row, whatever its note', () => {
	const cardCss = compile(card, { filename: 'ChoiceCard.svelte', css: 'external' }).css?.code ?? '';
	expect(cardCss).toMatch(/\.card\.[\w-]+ \{[^}]*display: grid;[^}]*align-content: start;/);
});
