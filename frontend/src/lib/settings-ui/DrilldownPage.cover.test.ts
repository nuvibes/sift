import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { drilldown } from './drilldown.svelte';
import DrilldownPage from './DrilldownPage.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

afterEach(() => {
	drilldown.close();
	Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
});

const page = (words: string) => createRawSnippet(() => ({ render: () => `<p>${words}</p>` }));

it('starts each page that opens at its own top, and scrolls nothing when it closes', () => {
	const scrolled: [Element, unknown][] = [];
	Element.prototype.scrollIntoView = function (this: Element, how) {
		scrolled.push([this, how]);
	};
	drawn = mount(DrilldownPage, {
		target: document.body,
		props: { behind: 'Tasks' }
	}) as Record<string, unknown>;
	flushSync();
	expect(scrolled).toEqual([]);

	drilldown.open('scan settings', page('first'));
	flushSync();
	const shown = document.querySelector('.sub-page');
	expect(shown?.textContent).toContain('first');
	expect(scrolled).toEqual([[shown, { block: 'start', behavior: 'auto' }]]);

	drilldown.open('generate settings', page('second'));
	flushSync();
	expect(scrolled).toHaveLength(2);

	drilldown.close();
	flushSync();
	expect(document.querySelector('.sub-page')).toBeNull();
	expect(scrolled).toHaveLength(2);
});
