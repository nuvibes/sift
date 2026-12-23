/* What a link to a setting does where its row is hidden, behind a page, or its pane closes. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet } from 'svelte';

import type { SettingEntry } from '$lib/settings-ui/settings';

const shown = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({ requestsInFlight: () => false }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: shown } }));

import { drawnOn, explainAbsentRows, hiddenBy, revealSetting } from './settings-anchor.svelte';
import { drilldown } from './drilldown.svelte';

function entry(key: string, over: Partial<SettingEntry> = {}): SettingEntry {
	return { key, value: null, default: null, label: key, ...over };
}

function pane(): HTMLElement {
	const body = document.createElement('div');
	body.className = 'section-body';
	document.body.append(body);
	return body;
}

beforeEach(() => {
	vi.useFakeTimers();
	Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
	vi.useRealTimers();
	vi.resetAllMocks();
	drilldown.close();
	document.body.innerHTML = '';
	Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
});

it('says a hidden row by the choice that hides it, in the words of the answer it holds', () => {
	const row = entry('a', { label: 'How often' });
	const choice = entry('b', {
		label: 'Check for copies',
		choices: ['never', 'daily'],
		choice_labels: ['Never', 'Each day']
	});
	expect(hiddenBy(row, choice, 'never')).toBe(
		'\u201cHow often\u201d is hidden while \u201cCheck for copies\u201d is set to \u201cNever\u201d.'
	);
});

it('says the answer as it is stored where the choice has no words for it', () => {
	const row = entry('a', { label: 'How often' });
	expect(hiddenBy(row, entry('b', { label: 'Copies kept' }), 3)).toBe(
		'\u201cHow often\u201d is hidden while \u201cCopies kept\u201d is set to \u201c3\u201d.'
	);
});

it('explains nothing about a row or a choice it has no name for', () => {
	const named = entry('a', { label: 'How often' });
	expect(hiddenBy(undefined, named, 1)).toBeNull();
	expect(hiddenBy(named, undefined, 1)).toBeNull();
	expect(hiddenBy(named, entry('b', { label: '' }), 1)).toBeNull();
});

it('names the screen a row is drawn on, as a link to it', async () => {
	pane();
	const stop = explainAbsentRows((key) =>
		key === 'copies.keep'
			? drawnOn('Which copy to keep', { href: '/duplicates', label: 'Near duplicates' })
			: null
	);
	const found = revealSetting('copies.keep');
	await vi.advanceTimersByTimeAsync(100);
	stop();

	await expect(found).resolves.toBe(false);
	expect(shown).toHaveBeenCalledExactlyOnceWith([
		'\u201cWhich copy to keep\u201d is set on ',
		expect.objectContaining({ text: 'Near duplicates', href: '/duplicates' })
	]);
});

it('closes the page standing over a pane to show a row on the pane itself', async () => {
	const body = pane();
	body.classList.add('away');
	const row = document.createElement('div');
	row.id = 'downloads.folder';
	body.append(row);
	drilldown.open(
		'More settings',
		createRawSnippet(() => ({ render: () => '<p>page</p>' }))
	);

	const found = revealSetting('downloads.folder');
	await vi.advanceTimersByTimeAsync(50);

	await expect(found).resolves.toBe(true);
	expect(drilldown.title).toBeNull();
	expect(row.dataset.siftFound).toBe('');
});

it('stops looking without a word when Settings closes under it', async () => {
	const body = pane();
	const found = revealSetting('appearance.no_such_row');
	await vi.advanceTimersByTimeAsync(200);
	body.remove();
	await vi.advanceTimersByTimeAsync(10_000);

	await expect(found).resolves.toBe(false);
	expect(shown).not.toHaveBeenCalled();
});
