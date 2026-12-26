import { flushSync, mount, unmount } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';

import HintProbe from './HintProbe.test.svelte';
import OnlyWhyProbe from './OnlyWhyProbe.test.svelte';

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

it('keeps its reason up when the greyed control is pressed, and goes when a live one is', async () => {
	const press = () => {
		host
			?.querySelector('button')
			?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
		flushSync();
	};
	await opened(true);
	press();
	expect(document.querySelector('[role="tooltip"]')?.textContent).toContain('Library tasks');

	unmount(mounted!);
	mounted = undefined;
	host?.remove();
	await opened(false);
	press();
	expect(document.querySelector('[role="tooltip"]')).toBeNull();
});

it('leaves on Escape', async () => {
	await opened();
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
	flushSync();
	expect(document.querySelector('[role="tooltip"]')).toBeNull();
});

describe('a Hint that speaks only its reason', () => {
	function probe(): { target: HTMLElement; box: HTMLInputElement } {
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(OnlyWhyProbe, { target: host }) as Record<string, unknown>;
		flushSync();
		return { target: host.querySelector('.target')!, box: host.querySelector('input')! };
	}

	function hover() {
		vi.useFakeTimers();
		host?.querySelector('.wrap')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		vi.runAllTimers();
		vi.useRealTimers();
		flushSync();
	}

	it('says it while there is one', () => {
		const { target } = probe();
		hover();
		const bubble = document.querySelector('[role="tooltip"]');
		expect(bubble?.querySelector('.heading')?.textContent).toBe('Save');
		expect(bubble?.textContent).toContain('Enter a name first.');
		expect(target.getAttribute('aria-describedby')).toBe(bubble?.id);
	});

	it('opens nothing without one, leaves the press in place, and lets Escape through', () => {
		const { target, box } = probe();
		const press = target.querySelector('button');
		box.value = 'Beach';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		hover();
		expect(document.querySelector('[role="tooltip"]')).toBeNull();
		expect(target.hasAttribute('aria-describedby')).toBe(false);
		expect(target.querySelector('button')).toBe(press);

		const reached = vi.fn();
		document.addEventListener('keydown', reached);
		press?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		document.removeEventListener('keydown', reached);
		expect(reached).toHaveBeenCalledOnce();
	});
});
