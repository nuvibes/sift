import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import Tooltip from './Tooltip.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

it('says its first word apart, in the colour of its kind, before the rest', async () => {
	drawn = mount(Tooltip, {
		target: document.body,
		props: {
			label: 'with two guests',
			lead: 'Shared',
			tone: 'share',
			held: true,
			children: createRawSnippet(() => ({ render: () => '<button>beach</button>' }))
		}
	}) as Record<string, unknown>;

	const bubble = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector('[role="tooltip"]');
		expect(found).not.toBeNull();
		return found!;
	});

	expect(words(bubble)).toBe('Shared with two guests');
	const lead = bubble.querySelector<HTMLElement>('.lead')!;
	expect(words(lead)).toBe('Shared');
	expect(lead.dataset.tone).toBe('share');
});
