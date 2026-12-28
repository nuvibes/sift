/*
 * The file panel on a phone held on its side: the picture has the whole height, and the strip with
 * the way out shares one line over its top edge with the file's bar. The unit environment answers
 * only a plain `screen` rule, so the sideways rule is read as one.
 */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/components/AssetView.svelte', async () => ({
	default: (await import('./AssetModalProbe.test.svelte')).default
}));

vi.mock('$lib/player/dwell.svelte', () => ({
	dwell: { pictures: false, load: async () => {} }
}));

import AssetModal from './AssetModal.svelte';
import source from './AssetModal.svelte?raw';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';

const SIDEWAYS =
	'@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px)';

let mounted: Record<string, unknown>;
let stage: HTMLElement;
let bar: HTMLElement;

beforeEach(() => {
	phoneWidth.yes = true;
	mounted = mount(AssetModal, {
		target: document.body,
		props: { id: 'f-here', onclose: () => {} }
	});
	flushSync();
	const body = document.querySelector('.sheet .body')!;
	stage = body.appendChild(document.createElement('div'));
	stage.className = 'stage';
	bar = body.appendChild(document.createElement('div'));
	bar.className = 'acts fills';
	expect(source).toContain(SIDEWAYS);
	applyStyles(source.replace(SIDEWAYS, '@media screen'), document.querySelector('.sheet'));
});

afterEach(() => {
	removeStyles();
	void unmount(mounted);
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

const look = (selector: string) => getComputedStyle(document.querySelector(selector)!);

it('gives the picture the row the strip stood in', () => {
	expect(look('.sheet').gridTemplateRows).toBe('minmax(0, 1fr)');
	expect(look('.sheet > .head').zIndex).toBe('1');
	expect(getComputedStyle(bar).position).toBe('absolute');
	expect(getComputedStyle(bar).inlineSize || getComputedStyle(bar).width).toBe('var(--strip-bar)');
});

it('takes the strip and the bar away with the controls, and brings them back', () => {
	const seen = () => [look('.sheet > .head').opacity, getComputedStyle(bar).opacity];
	expect(seen()).not.toContain('0');

	stage.classList.add('resting');
	expect(seen()).toEqual(['0', '0']);

	stage.classList.remove('resting');
	expect(seen()).not.toContain('0');
});
