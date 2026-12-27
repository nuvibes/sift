import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import KeptPill from './KeptPill.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

function draw(props: Partial<ComponentProps<typeof KeptPill>> = {}): HTMLElement {
	const host = document.body.appendChild(document.createElement('div'));
	drawn = mount(KeptPill, {
		target: host,
		props: { id: 'k1', name: 'runway clips', onapply: vi.fn(), ...props }
	}) as Record<string, unknown>;
	flushSync();
	return host;
}

it('offers its verbs on a right-click anywhere on the pill, over the one kept thing', async () => {
	const run = vi.fn();
	const onapply = vi.fn();
	const host = draw({
		onapply,
		verbs: [{ id: 'rename', label: 'Rename', icon: 'edit', run }]
	});

	host
		.querySelector('.name')!
		.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
	const row = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector<HTMLElement>('[role="menu"] [role="menuitem"]');
		expect(found).not.toBeNull();
		return found!;
	});
	expect(words(row)).toBe('Rename');
	row.click();
	flushSync();

	expect(run).toHaveBeenCalledOnce();
	expect(run.mock.calls[0][0]).toEqual(['k1']);
	expect(onapply).not.toHaveBeenCalled();
});

it('wears the accent and a filled glyph while it is in force, and says so', () => {
	const seen = (applied: boolean) => {
		const host = draw({ icon: 'filter_alt', applied });
		return [
			host.querySelector('.kept')!.classList.contains('applied'),
			host.querySelector('.name .icon')!.classList.contains('filled'),
			host.querySelector('.name')!.getAttribute('aria-current')
		];
	};
	expect(seen(false)).toEqual([false, false, null]);
	expect(seen(true)).toEqual([true, true, 'true']);
});

it('cannot be put on again while it is being saved', () => {
	const onapply = vi.fn();
	const host = draw({ busy: true, icon: 'filter_alt', onapply });
	const pill = host.querySelector<HTMLButtonElement>('.name')!;

	pill.click();

	expect(onapply).not.toHaveBeenCalled();
	expect(pill.getAttribute('aria-busy')).toBe('true');
	expect(pill.querySelector('[aria-label="Saving runway clips"]')).not.toBeNull();
});
