import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import Documentation from './Documentation.svelte';
import { COPY } from './Documentation.search';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.doUnmock('$lib/generated/docs/pages');
});

function open(): void {
	drawn = mount(Documentation, { target: document.body }) as Record<string, unknown>;
}

/* First, as the pages are read once and kept from then on. */
it('says so when the pages cannot be read', async () => {
	vi.doMock('$lib/generated/docs/pages', () => {
		throw new Error('missing');
	});
	open();

	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.docs')?.textContent).toContain(COPY.failed);
	});
	expect(document.querySelector('.doc-menu')).toBeNull();
});

it('leaves a click with Ctrl held to the browser, and stays on the contents', async () => {
	open();
	const link = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector<HTMLAnchorElement>('.doc-menu a');
		expect(found).not.toBeNull();
		return found!;
	});
	let taken: boolean | null = null;
	/* The browser's own follow is stopped here, after the page had its say. */
	const last = (event: Event) => {
		taken = event.defaultPrevented;
		event.preventDefault();
	};
	window.addEventListener('click', last, { once: true });

	link.dispatchEvent(
		new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ctrlKey: true })
	);
	flushSync();

	expect(taken).toBe(false);
	expect(document.querySelector('.doc-title')).toBeNull();
	expect(document.querySelector('.doc-menu')).not.toBeNull();
});
