import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';

import Heart from './Heart.svelte';

let host: HTMLElement;

afterEach(() => {
	host?.remove();
	vi.useRealTimers();
});

function render(props: { favorite: boolean; onchange?: (favorite: boolean) => void }) {
	host = document.createElement('div');
	document.body.append(host);
	const heart = $state({ ...props });
	mount(Heart, { target: host, props: heart });
	flushSync();
	return {
		heart,
		button: () => host.querySelector('.heart') as HTMLElement,
		kicking: () => host.querySelector('.heart.popped') !== null
	};
}

describe('the kick', () => {
	it('happens when a file becomes a favourite', () => {
		vi.useFakeTimers();
		const drawn = render({ favorite: false });

		drawn.heart.favorite = true;
		flushSync();

		expect(drawn.kicking()).toBe(true);
	});

	it('and is over a moment later', () => {
		vi.useFakeTimers();
		const drawn = render({ favorite: false });
		drawn.heart.favorite = true;
		flushSync();

		vi.advanceTimersByTime(400);
		flushSync();

		expect(drawn.kicking(), 'the heart is left mid-animation').toBe(false);
	});

	it('survives the server confirming the write', () => {
		vi.useFakeTimers();
		host = document.createElement('div');
		document.body.append(host);
		const held = $state({ answer: { favorite: false } });
		mount(Heart, {
			target: host,
			props: {
				get favorite() {
					return held.answer.favorite;
				}
			}
		});
		flushSync();

		held.answer = { favorite: true };
		flushSync();
		expect(host.querySelector('.heart.popped')).not.toBeNull();

		vi.advanceTimersByTime(80);
		held.answer = { favorite: true };
		flushSync();
		vi.advanceTimersByTime(400);
		flushSync();

		expect(host.querySelector('.heart.popped'), 'the heart is stuck mid-kick').toBeNull();
	});

	it('does not happen on a heart that arrives already filled', () => {
		vi.useFakeTimers();
		const drawn = render({ favorite: true });

		expect(drawn.kicking()).toBe(false);
	});

	it('does not happen when a file stops being a favourite', () => {
		vi.useFakeTimers();
		const drawn = render({ favorite: true });

		drawn.heart.favorite = false;
		flushSync();

		expect(drawn.kicking()).toBe(false);
	});
});

describe('the press', () => {
	it('asks for the opposite of what it is', () => {
		const changes: boolean[] = [];
		const drawn = render({ favorite: false, onchange: (next) => changes.push(next) });

		drawn.button().click();
		flushSync();

		expect(changes).toEqual([true]);
	});
});
