import { afterEach, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import FormCard from './FormCard.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

it('is a plain block with its words, its fields and its actions where nothing is submitted', () => {
	const snippet = (html: string) => createRawSnippet(() => ({ render: () => html }));
	drawn = mount(FormCard, {
		target: document.body,
		props: {
			title: 'Import a copy',
			help: 'Drop a file here.',
			active: true,
			'data-testid': 'import-card',
			children: snippet('<input />'),
			actions: snippet('<button type="submit">Choose</button>')
		}
	}) as Record<string, unknown>;
	flushSync();

	const card = document.querySelector<HTMLElement>('[data-testid="import-card"]')!;
	expect(document.querySelector('form')).toBeNull();
	expect(card.classList.contains('active')).toBe(true);
	expect(card.querySelector('h3')?.textContent).toBe('Import a copy');
	expect(card.querySelector('.help')?.textContent).toBe('Drop a file here.');
	expect(card.querySelector('input')).not.toBeNull();
	expect(card.querySelector('.actions button')?.textContent).toBe('Choose');
});
