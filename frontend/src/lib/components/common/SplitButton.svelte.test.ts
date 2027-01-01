import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import { createRawSnippet } from 'svelte';

import SplitButton from './SplitButton.svelte';
import splitSource from './SplitButton.svelte?raw';

let host: HTMLElement;

afterEach(() => {
	host?.remove();
	document.body.innerHTML = '';
});

const words = (text: string) => createRawSnippet(() => ({ render: () => `<span>${text}</span>` }));

function draw(props: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	mount(SplitButton, {
		target: host,
		props: {
			trailingLabel: 'More ways to do this',
			children: words('Generate now'),
			...props
		}
	});
	flushSync();
}

function lead(): HTMLButtonElement {
	const found = host.querySelector<HTMLButtonElement>('.half.lead button');
	if (!found) throw new Error('there is no main half');
	return found;
}

function trail(): HTMLButtonElement {
	const found = host.querySelector<HTMLButtonElement>('.half.trail button');
	if (!found) throw new Error('there is no trailing half');
	return found;
}

function press(button: HTMLElement) {
	button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
	flushSync();
}

describe('one control, two actions', () => {
	it('is two real buttons, so each is separately focusable and separately named', () => {
		draw();

		expect(host.querySelectorAll('button')).toHaveLength(2);
		expect(lead().textContent).toContain('Generate now');
		expect(trail().getAttribute('aria-label')).toBe('More ways to do this');
	});

	it('announces the pair as one thing', () => {
		draw();
		expect(host.querySelector('.split')?.getAttribute('role')).toBe('group');
	});
});

describe('which half the caller reaches', () => {
	it('sends the caller-s own press to the MAIN half and nowhere else', () => {
		const onclick = vi.fn();
		const ontrailing = vi.fn();
		draw({ onclick, ontrailing });

		press(lead());
		expect(onclick).toHaveBeenCalledTimes(1);
		expect(ontrailing).not.toHaveBeenCalled();

		press(trail());
		expect(ontrailing).toHaveBeenCalledTimes(1);
		expect(onclick, 'the caller-s press reached the trailing half too').toHaveBeenCalledTimes(1);
	});

	it('reports the trailing half-s hover separately from the main half-s', () => {
		const onmouseenter = vi.fn();
		const ontrailingenter = vi.fn();
		draw({ onmouseenter, ontrailingenter });

		trail().dispatchEvent(new MouseEvent('mouseenter'));
		flushSync();

		expect(ontrailingenter).toHaveBeenCalledTimes(1);
		expect(
			onmouseenter,
			'the main half-s hover fired from the trailing one'
		).not.toHaveBeenCalled();
	});
});

describe('what is unavailable', () => {
	it('takes the trailing half alone when only that action cannot be done', () => {
		draw({ trailingDisabled: true });

		expect(trail().disabled).toBe(true);
		expect(lead().disabled, 'the main half went with it').toBe(false);
	});

	it('takes the pair when the whole control is unavailable', () => {
		draw({ disabled: true });

		expect(lead().disabled).toBe(true);
		expect(trail().disabled, 'the trailing half stayed pressable').toBe(true);
	});
});

describe('the trailing half as a door', () => {
	it('opens a menu instead of firing its own action', () => {
		const ontrailing = vi.fn();
		draw({ menu: words('a row'), ontrailing });

		expect(trail().getAttribute('aria-haspopup')).toBe('menu');
		press(trail());

		expect(ontrailing).not.toHaveBeenCalled();
	});

	it('names the door, for anybody who cannot see the chevron', () => {
		draw({ menu: words('a row') });
		expect(trail().getAttribute('aria-label')).toBe('More ways to do this');
	});

	it('keeps the caller-s own props off the door half as well', () => {
		const onclick = vi.fn();
		const onmouseenter = vi.fn();
		draw({ menu: words('a row'), onclick, onmouseenter });

		press(trail());
		trail().dispatchEvent(new MouseEvent('mouseenter'));
		flushSync();

		expect(onclick, 'the caller-s press reached the door').not.toHaveBeenCalled();
		expect(onmouseenter, 'the caller-s hover reached the door').not.toHaveBeenCalled();
	});
});

describe('a door on each half', () => {
	it('opens a menu from the MAIN half instead of firing the caller-s press', () => {
		const onclick = vi.fn();
		draw({ leadMenu: words('a place'), leadMenuLabel: 'Add this file to', onclick });

		expect(lead().getAttribute('aria-haspopup')).toBe('menu');
		press(lead());

		expect(onclick).not.toHaveBeenCalled();
	});

	it('keeps the words on the main half when it becomes a door', () => {
		draw({ leadMenu: words('a place'), leadMenuLabel: 'Add this file to' });

		expect(lead().textContent).toContain('Generate now');
	});

	it('is still two separately named buttons, one door each', () => {
		draw({
			leadMenu: words('a place'),
			leadMenuLabel: 'Add this file to',
			menu: words('a row')
		});

		expect(host.querySelectorAll('button')).toHaveLength(2);
		expect(lead().getAttribute('aria-haspopup')).toBe('menu');
		expect(trail().getAttribute('aria-haspopup')).toBe('menu');
		expect(trail().getAttribute('aria-label')).toBe('More ways to do this');
	});

	it('takes the pair when the whole control is unavailable, doors included', () => {
		draw({
			leadMenu: words('a place'),
			leadMenuLabel: 'Add this file to',
			menu: words('a row'),
			disabled: true
		});

		expect(lead().disabled).toBe(true);
		expect(trail().disabled).toBe(true);
	});
});

describe('it cannot grow past what it is in', () => {
	const styles = splitSource.slice(splitSource.lastIndexOf('<style>'));

	it('caps the pair at its container', () => {
		expect(styles).toContain('max-inline-size: 100%');
	});

	it('lets the half with the words give way, and wrap rather than be cut', () => {
		const lead = styles.slice(styles.indexOf('\t.lead {'), styles.indexOf('\t.trail {'));
		expect(lead).toContain('flex: 0 1 auto');
		expect(lead).toContain('min-inline-size: 0');
		expect(lead).toContain('white-space: normal');
	});

	it('never squeezes the chevron, which is the only way to the rest of the acts', () => {
		const trail = styles.slice(styles.indexOf('\t.trail {'));
		expect(trail).toContain('flex: 0 0 auto');
		expect(trail).not.toContain('min-inline-size: 0');
	});
});

it('turns the main half to its arc while busy and takes no press on either half', () => {
	draw({ busy: true, icon: 'add', ontrailing: vi.fn() });
	expect(lead().querySelector('.spinner')).not.toBeNull();
	expect(lead().disabled).toBe(true);
	expect(trail().disabled).toBe(true);
});
