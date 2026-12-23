/* A row of words drawn as one switch, and the rule under a filter's words. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { reactiveProps, words } from '$lib/design/testing.svelte';
import Tabs, { type TabChoice } from './Tabs.svelte';

const THREE: TabChoice[] = [
	{ id: 'all', label: 'All', count: 1200 },
	{ id: 'open', label: 'Open', count: 0 },
	{ id: 'shut', label: 'Shut', attention: 'One needs an answer' }
];

const onselect = vi.fn();
let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	onselect.mockReset();
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	vi.restoreAllMocks();
	document.body.innerHTML = '';
});

interface Given {
	tabs: TabChoice[];
	current: string;
	onselect: (id: string) => void;
	look?: 'rule' | 'segmented';
	keepFocus?: boolean;
	controls?: string;
}

function draw(more: Partial<Given> = {}): Given {
	const props = reactiveProps<Given>({ tabs: THREE, current: 'all', onselect, ...more });
	drawn = mount(Tabs, { target: host, props }) as Record<string, unknown>;
	flushSync();
	return props;
}

const tabs = () => [...host.querySelectorAll<HTMLElement>('[role="tab"]')];
const lit = () =>
	tabs()
		.filter((one) => one.getAttribute('aria-selected') === 'true')
		.map((one) => one.querySelector('.tab')?.childNodes[0]?.textContent?.trim());

describe('a switch of words', () => {
	it('draws every word with what is behind it, and what waits on a person', () => {
		draw({ look: 'segmented', controls: 'the-list' });
		expect(host.querySelector('.segmented [role="tablist"]')).not.toBeNull();
		expect(words(tabs()[0])).toBe(`All${(1200).toLocaleString()}`);
		expect(words(tabs()[1])).toBe('Open');
		expect(tabs()[2].querySelector('.attention [aria-label]')?.getAttribute('aria-label')).toBe(
			'One needs an answer'
		);
		expect(tabs().map((one) => one.getAttribute('aria-controls'))).toEqual(
			THREE.map(() => 'the-list')
		);
	});

	it('asks for the one pressed, and lights it only once the caller has moved', () => {
		const props = draw({ look: 'segmented' });
		tabs()[1].click();
		flushSync();
		expect(onselect).toHaveBeenCalledExactlyOnceWith('open');
		expect(lit()).toEqual(['All']);

		props.current = 'open';
		flushSync();
		expect(lit()).toEqual(['Open']);
		expect(tabs().map((one) => one.tabIndex)).toEqual([-1, 0, -1]);

		tabs()[1].click();
		expect(onselect, 'it asked again for the one showing').toHaveBeenCalledOnce();
	});

	it.each([true, false])(
		'leaves the caret where it was on a press only when told to: %s',
		(keep) => {
			draw({ look: 'segmented', keepFocus: keep });
			const press = new MouseEvent('mousedown', { bubbles: true, cancelable: true });
			tabs()[1].dispatchEvent(press);
			expect(press.defaultPrevented).toBe(keep);
		}
	);
});

describe('the rule under a filter of words', () => {
	/* jsdom lays nothing out: each word sits 4 across and 2 down in its button, 60 wide and 20 tall,
	   and the buttons stand 100 apart in the row, 5 down. */
	beforeEach(() => {
		const at = (one: HTMLElement) => tabs().findIndex((tab) => tab === one);
		const laid = (name: string, read: (one: HTMLElement) => unknown) =>
			vi.spyOn(HTMLElement.prototype, name as 'offsetLeft', 'get').mockImplementation(function (
				this: HTMLElement
			) {
				return read(this) as number;
			});
		const word = (one: HTMLElement) => one.classList.contains('tab');
		laid('offsetLeft', (one) => (word(one) ? 4 : at(one) * 100));
		laid('offsetTop', (one) => (word(one) ? 2 : 5));
		laid('offsetWidth', (one) => (word(one) ? 60 : 0));
		laid('offsetHeight', (one) => (word(one) ? 20 : 0));
		laid('offsetParent', (one) =>
			word(one) ? one.closest('[role="tab"]') : one.closest('[role="tablist"]')
		);
	});

	const rule = () => {
		const style = host.querySelector<HTMLElement>('.under')!.style;
		return ['--x', '--y', '--w', '--crossed'].map((name) => style.getPropertyValue(name));
	};

	it('is as wide as the word and sits at its foot, wherever its button stands', () => {
		draw({ tabs: THREE.map((tab) => ({ ...tab, id: `rule-${tab.id}` })), current: 'rule-shut' });
		expect(rule()).toEqual(['204px', '27px', '60px', '0']);
	});

	it('travels to the next word, counting the ones it passes', () => {
		const props = draw({
			tabs: THREE.map((tab) => ({ ...tab, id: `go-${tab.id}` })),
			current: 'go-all'
		});
		expect(rule()).toEqual(['4px', '27px', '60px', '0']);
		props.current = 'go-shut';
		flushSync();
		expect(rule()).toEqual(['204px', '27px', '60px', '2']);
	});
});
