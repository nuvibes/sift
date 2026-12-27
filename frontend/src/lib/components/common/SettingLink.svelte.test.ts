/* A link to one setting: a real address for a new tab, and a plain click opens it over the page. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

const navigation = vi.hoisted(() => ({ goto: vi.fn(), replaceState: vi.fn(), pushState: vi.fn() }));
vi.mock('$app/navigation', () => navigation);

import SettingLink from './SettingLink.svelte';

const words = createRawSnippet(() => ({ render: () => '<span>Workers</span>' }));

let drawn: Record<string, unknown> | null = null;

function draw(props: { section: string; setting?: string; find?: string }): HTMLAnchorElement {
	drawn = mount(SettingLink, { target: document.body, props: { ...props, children: words } });
	flushSync();
	return document.querySelector<HTMLAnchorElement>('a.setting-link')!;
}

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	navigation.pushState.mockClear();
});

describe('a link to a setting', () => {
	it('is a real address that names the setting', () => {
		const link = draw({ section: 'performance', setting: 'workers' });

		expect(link.textContent).toBe('Workers');
		expect(link.getAttribute('href')).toContain('/settings/performance');
		expect(link.getAttribute('href')).toContain('workers');
	});

	it('opens the setting over the page on a plain click, and leaves the page where it is', () => {
		const link = draw({ section: 'performance', setting: 'workers' });
		const click = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 });

		link.dispatchEvent(click);

		expect(click.defaultPrevented).toBe(true);
		expect(navigation.pushState).toHaveBeenCalledWith(link.getAttribute('href'), {
			settings: 'performance'
		});
	});

	it('leaves a click with Ctrl held to the browser, which opens a tab', () => {
		const link = draw({ section: 'performance', setting: 'workers' });
		const click = new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true });

		link.dispatchEvent(click);

		expect(click.defaultPrevented).toBe(false);
		expect(navigation.pushState).not.toHaveBeenCalled();
	});
});
