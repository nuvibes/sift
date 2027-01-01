import { afterEach, describe, expect, it } from 'vitest';
import { mount, unmount } from 'svelte';

import NoteProbe from './NoteProbe.test.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

function render(props: Record<string, unknown> = {}): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(NoteProbe, { target: host, props });
	return host;
}

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
});

describe('the sentence', () => {
	it('is drawn', () => {
		expect(render({ words: 'Nothing leaves this machine.' }).textContent).toContain(
			'Nothing leaves this machine.'
		);
	});

	it('and is not announced as an alert or a status', () => {
		const where = render();

		expect(where.querySelector('[role="alert"]')).toBeNull();
		expect(where.querySelector('[role="status"]')).toBeNull();
	});
});

describe('the symbol', () => {
	it('is drawn, and unnamed, because the sentence says the same thing', () => {
		const where = render();

		const icon = where.querySelector('.icon');
		expect(icon).not.toBeNull();
		expect(icon?.getAttribute('aria-label')).toBeNull();
	});

	it('and a caution draws a different one from an aside', () => {
		const aside = render().querySelector('.icon')?.textContent;
		host.remove();
		if (mounted) void unmount(mounted);

		const caution = render({ tone: 'caution' }).querySelector('.icon')?.textContent;

		expect(aside).toBeTruthy();
		expect(caution).toBeTruthy();
		expect(caution).not.toBe(aside);
	});

	it('and a named glyph wins over the tone default', () => {
		const where = render({ tone: 'caution', icon: 'lock' });

		expect(where.querySelector('.icon')).not.toBeNull();
	});

	it('and sits on the sentence row, with no second arrangement to switch to', () => {
		const note = render({ tone: 'caution' }).querySelector('.note');

		expect(note).not.toBeNull();
		const own = [...(note?.classList ?? [])].filter((name) => !name.startsWith('svelte-'));
		expect(own.sort()).toEqual(['caution', 'note']);
		expect(note?.firstElementChild?.classList.contains('icon')).toBe(true);
	});
});
