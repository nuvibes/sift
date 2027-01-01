import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';

import TooltipProbe from './TooltipProbe.test.svelte';

let host: HTMLElement | undefined;
let mounted: Record<string, unknown> | undefined;

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = undefined;
	vi.unstubAllGlobals();
	host?.remove();
	host = undefined;
});

async function open(): Promise<{ wrap: HTMLElement; control: HTMLButtonElement }> {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(TooltipProbe, { target: host }) as Record<string, unknown>;
	flushSync();
	const wrap = host.querySelector<HTMLElement>('.wrap');
	const control = host.querySelector<HTMLButtonElement>('button');
	if (!wrap || !control) throw new Error('the tooltip drew nothing to point at');
	wrap.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await vi.waitFor(() => {
		flushSync();
		if (!document.querySelector('[role="tooltip"]')) throw new Error('no label yet');
	});
	return { wrap, control };
}

function afterTheCheck(): Promise<void> {
	return new Promise((done) => setTimeout(done, 0));
}

it('keeps the label when focus goes and comes straight back', async () => {
	const { wrap, control } = await open();
	control.focus();

	wrap.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
	control.focus();
	await afterTheCheck();
	flushSync();

	expect(document.querySelector('[role="tooltip"]')).not.toBeNull();
});

it('takes the label away when focus has genuinely left', async () => {
	const { wrap, control } = await open();
	control.focus();
	const elsewhere = document.createElement('button');
	document.body.append(elsewhere);

	elsewhere.focus();
	wrap.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
	await afterTheCheck();
	flushSync();

	expect(document.querySelector('[role="tooltip"]')).toBeNull();
	elsewhere.remove();
});

it('goes out of sight with a control that is scrolled away, and comes back with it', async () => {
	let tell: IntersectionObserverCallback = () => {};
	const watched: Element[] = [];
	const disconnect = vi.fn();
	vi.stubGlobal(
		'IntersectionObserver',
		class {
			constructor(said: IntersectionObserverCallback) {
				tell = said;
			}
			observe = (one: Element) => watched.push(one);
			disconnect = disconnect;
		}
	);
	const report = (isIntersecting: boolean) => {
		tell([{ isIntersecting }] as IntersectionObserverEntry[], {} as IntersectionObserver);
		flushSync();
	};
	const { wrap } = await open();
	const label = document.querySelector('[role="tooltip"]')!;
	expect(watched).toEqual([wrap]);
	expect(label.classList).toContain('placed');

	report(false);
	expect(label.classList).not.toContain('placed');
	report(true);
	expect(label.classList).toContain('placed');

	wrap.dispatchEvent(new PointerEvent('pointerleave'));
	flushSync();
	expect(disconnect).toHaveBeenCalled();
});

it('is only allowed to be squeezed below its content when the caller asks', () => {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(TooltipProbe, { target: host }) as Record<string, unknown>;
	flushSync();

	expect(host.querySelector('.wrap')?.classList.contains('shrinks')).toBe(false);

	unmount(mounted);
	mounted = mount(TooltipProbe, { target: host, props: { shrinks: true } }) as Record<
		string,
		unknown
	>;
	flushSync();

	expect(host.querySelector('.wrap')?.classList.contains('shrinks')).toBe(true);
});

function measured(el: Element, rect: { top: number; left: number; width: number; height: number }) {
	el.getBoundingClientRect = () =>
		({ ...rect, right: rect.left + rect.width, bottom: rect.top + rect.height }) as DOMRect;
}

async function openedAt(top: number): Promise<HTMLElement> {
	const { wrap } = await open();
	const bubble = document.querySelector<HTMLElement>('[role="tooltip"]');
	if (!bubble) throw new Error('no label');
	measured(wrap, { top, left: 300, width: 40, height: 28 });
	measured(bubble, { top: 0, left: 0, width: 80, height: 24 });
	window.dispatchEvent(new Event('resize'));
	flushSync();
	return bubble;
}

it('opens below a control that sits under the title strip, never on top of it', async () => {
	document.documentElement.style.setProperty('--window-chrome', '36px');
	try {
		const bubble = await openedAt(40);
		const y = parseFloat(bubble.style.top);
		expect(y, 'the label sat under the strip').toBeGreaterThanOrEqual(36);
		expect(
			y,
			'the label was clamped over its control rather than flipped below it'
		).toBeGreaterThan(40 + 28);
	} finally {
		document.documentElement.style.removeProperty('--window-chrome');
	}
});

it('keeps a label above a control that has room above it', async () => {
	const bubble = await openedAt(400);
	expect(parseFloat(bubble.style.top)).toBeLessThan(400);
});

function key(control: HTMLElement, name: string): void {
	control.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }));
	flushSync();
}

it('takes the label away when a key opens the control, so the next Escape reaches the list', async () => {
	const { control } = await open();
	control.setAttribute('aria-haspopup', 'listbox');
	const heard: string[] = [];
	const listen = (event: KeyboardEvent) => heard.push(event.key);
	document.addEventListener('keydown', listen);
	try {
		key(control, 'Enter');
		expect(document.querySelector('[role="tooltip"]'), 'Enter left the label up').toBeNull();
		key(control, 'Escape');
		expect(heard, 'the label kept the Escape the list was owed').toContain('Escape');
	} finally {
		document.removeEventListener('keydown', listen);
	}
});

it('counts an arrow as a press only on a control that opens something', async () => {
	const { control } = await open();
	key(control, 'ArrowDown');
	expect(document.querySelector('[role="tooltip"]'), 'an arrow on a plain control').not.toBeNull();
	control.setAttribute('aria-haspopup', 'listbox');
	key(control, 'ArrowDown');
	expect(document.querySelector('[role="tooltip"]'), 'an arrow that opens a list').toBeNull();
});

it('shows the label while its owner holds it, with no pointer or focus, and hides it on letting go', async () => {
	host = document.createElement('div');
	document.body.append(host);
	const probe = mount(TooltipProbe, { target: host }) as { hold: (next: boolean) => void };
	mounted = probe as unknown as Record<string, unknown>;
	flushSync();
	expect(document.querySelector('[role="tooltip"]'), 'shown with nothing holding it').toBeNull();

	probe.hold(true);
	await vi.waitFor(() => {
		flushSync();
		if (!document.querySelector('[role="tooltip"]')) throw new Error('not shown while held');
	});

	probe.hold(false);
	flushSync();
	expect(document.querySelector('[role="tooltip"]'), 'left up after letting go').toBeNull();
});

it('keeps a held label up when the pointer leaves it', async () => {
	const { wrap } = await open();
	const probe = mounted as unknown as { hold: (next: boolean) => void };
	probe.hold(true);
	flushSync();

	wrap.dispatchEvent(new PointerEvent('pointerleave'));
	flushSync();
	expect(
		document.querySelector('[role="tooltip"]'),
		'let go by the pointer leaving'
	).not.toBeNull();

	probe.hold(false);
	wrap.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	wrap.dispatchEvent(new PointerEvent('pointerleave'));
	flushSync();
	expect(document.querySelector('[role="tooltip"]'), 'a label nobody holds stayed').toBeNull();
});

it('draws its arrow on the side it was placed, pointing at the control', async () => {
	const { wrap } = await open();
	wrap.getBoundingClientRect = () => new DOMRect(300, 0, 40, 20);
	window.dispatchEvent(new Event('resize'));
	flushSync();
	const bubble = document.querySelector<HTMLElement>('[role="tooltip"]');
	expect(bubble?.dataset.tipSide).toBe('bottom');
	expect(bubble?.style.getPropertyValue('--tip-arrow')).toMatch(/px$/);
});

it('shows for a control the keyboard moved to, and not for one a closing menu hands focus back to', async () => {
	const { control } = await open();
	const key = (name: string) =>
		window.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }));
	// quirk: jsdom does not match :focus-visible on an element focused by script
	vi.spyOn(control, 'matches').mockReturnValue(true);
	const label = () => document.querySelector('[role="tooltip"]');
	key('Escape');
	flushSync();
	expect(label()).toBeNull();

	control.focus();
	await new Promise((done) => setTimeout(done, 50));
	flushSync();
	expect(label(), 'the label took the next Escape').toBeNull();

	control.blur();
	key('Tab');
	control.focus();
	await vi.waitFor(() => {
		flushSync();
		expect(label()).not.toBeNull();
	});
});

it('is dismissed by Escape when a pointer opened it and focus is elsewhere', async () => {
	await open();
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
	flushSync();
	expect(document.querySelector('[role="tooltip"]')).toBeNull();
});
