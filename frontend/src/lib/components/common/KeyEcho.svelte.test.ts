import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { IconName } from '$lib/design/icons';

import KeyEcho from './KeyEcho.svelte';

let instance: ReturnType<typeof mount> | null = null;
let host: HTMLElement;

beforeEach(() => {
	vi.useFakeTimers();
	host = document.createElement('div');
	document.body.appendChild(host);
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host.remove();
	vi.useRealTimers();
});

function put(props: {
	icon: IconName;
	label: string;
	muted?: boolean;
	detail?: string;
	press?: number;
}) {
	const state = $state({ ...props });
	instance = mount(KeyEcho, { target: host, props: state });
	flushSync();
	return state;
}

function badge(): HTMLElement | null {
	return host.querySelector('.key-echo');
}

describe('the echo of a key that changed something', () => {
	it('says nothing about the state it was drawn in', () => {
		put({ icon: 'repeat', label: 'Repeat all', press: 0 });

		expect(badge()).toBeNull();
	});

	it('shows the state a press left behind, named for a screen reader', () => {
		const showing = put({ icon: 'repeat', label: 'Repeat all', press: 0 });

		showing.icon = 'repeat_one';
		showing.label = 'Repeat one';
		showing.press = 1;
		flushSync();

		expect(badge()?.getAttribute('aria-label')).toBe('Repeat one');
	});

	it('stays quiet when the state changes with no press behind it', () => {
		const showing = put({ icon: 'repeat', label: 'Repeat all', press: 3 });

		showing.icon = 'repeat_one';
		showing.label = 'Repeat one';
		flushSync();

		expect(badge()).toBeNull();
	});

	it('echoes a press that changed nothing', () => {
		const showing = put({ icon: 'repeat', label: 'Repeat all', press: 1 });

		showing.press = 2;
		flushSync();

		expect(badge()?.getAttribute('aria-label')).toBe('Repeat all');
	});

	it('says the number beside the glyph, and in the name', () => {
		const showing = put({ icon: 'volume_up', label: 'Volume', detail: '+2 (54)', press: 0 });

		showing.press = 1;
		flushSync();

		expect(badge()?.querySelector('.detail')?.textContent).toBe('+2 (54)');
		expect(badge()?.getAttribute('aria-label')).toBe('Volume +2 (54)');
	});

	it('is a glyph and nothing else when there is no number worth saying', () => {
		const showing = put({ icon: 'repeat', label: 'Repeat all', press: 0 });

		showing.press = 1;
		flushSync();

		expect(badge()?.querySelector('.detail')).toBeNull();
		expect(badge()?.classList.contains('worded')).toBe(false);
	});

	it('goes again on its own, without being told to', async () => {
		vi.useRealTimers();
		const showing = put({ icon: 'repeat', label: 'Repeat all', press: 0 });
		showing.label = 'Repeat one';
		showing.icon = 'repeat_one';
		showing.press = 1;
		flushSync();
		expect(badge()).not.toBeNull();

		await vi.waitFor(
			() => {
				flushSync();
				if (badge()) throw new Error('still up');
			},
			{ timeout: 4000 }
		);
	});

	it('draws the off answer differently, because two answers share one glyph', () => {
		const showing = put({ icon: 'repeat', label: 'Repeat all', press: 0 });

		showing.label = 'Stop at the end';
		showing.muted = true;
		showing.press = 1;
		flushSync();

		expect(badge()?.classList.contains('unlit')).toBe(true);
	});
});
