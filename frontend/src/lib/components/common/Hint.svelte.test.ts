import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';

import HintProbe from './HintProbe.test.svelte';

let host: HTMLElement | undefined;
let mounted: Record<string, unknown> | undefined;

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = undefined;
	host?.remove();
	host = undefined;
});

async function opened(disabled = false): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(HintProbe, { target: host, props: { disabled } }) as Record<string, unknown>;
	flushSync();
	host.querySelector('.wrap')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	return vi.waitFor(() => {
		flushSync();
		const bubble = document.querySelector<HTMLElement>('[role="tooltip"]');
		if (!bubble) throw new Error('no hint yet');
		return bubble;
	});
}

it('shows a heading and one sentence, and describes its control', async () => {
	const bubble = await opened();
	expect(bubble.querySelector('.heading')?.textContent).toBe('Turbo mode');
	expect(bubble.textContent).toContain(
		'Library tasks use the whole computer until you turn it off.'
	);
	const target = host?.querySelector('.target');
	expect(target?.getAttribute('aria-describedby')).toBe(bubble.id);
});

it('holds nothing that can be pressed or focused', async () => {
	const bubble = await opened();
	expect(bubble.querySelector('button, a, input, select, textarea, [tabindex]')).toBeNull();
});

it('opens on a greyed control, which is where it says why', async () => {
	const bubble = await opened(true);
	expect(bubble.querySelector('.heading')).not.toBeNull();
});

it('leaves on Escape', async () => {
	await opened();
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
	flushSync();
	expect(document.querySelector('[role="tooltip"]')).toBeNull();
});
