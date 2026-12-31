/* Who Sift can recognize, while the list is on its way and once it could not be read. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { SvelteMap } from 'svelte/reactivity';

const mocks = vi.hoisted(() => ({ knownPeople: vi.fn() }));

vi.mock('$lib/people/faces.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/people/faces.svelte')>()),
	knownPeople: mocks.knownPeople,
	startersOffer: async () => ({ people: 0 })
}));
vi.mock('$lib/people/fingerprint-offers', () => ({
	waitingFingerprints: async () => ({ items: [] }),
	removeWaitingFingerprints: vi.fn(),
	makePersonFromFingerprints: vi.fn()
}));
vi.mock('$lib/people/fingerprint-subscriptions', () => ({
	subscriptions: vi.fn(async () => []),
	subscribe: vi.fn(),
	pauseSubscription: vi.fn(),
	checkSubscription: vi.fn(),
	unsubscribe: vi.fn()
}));

import type { SettingEntry } from '$lib/settings-ui/settings';
import FacesLists from './FacesLists.svelte';
import { noServerAt } from '../../test-setup';

noServerAt('/api/creator-art');
noServerAt('/api/faces/packs');
noServerAt('/api/libraries');
noServerAt('/api/jobs');

const UNREAD = "Sift couldn't load this list.";

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.knownPeople.mockReset();
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
});

it('draws a skeleton while the list is on its way, and says so only when it could not be read', async () => {
	let refuse!: (why: Error) => void;
	mocks.knownPeople.mockReturnValue(new Promise((_, reject) => (refuse = reject)));
	drawn = mount(FacesLists, {
		target: host,
		props: {
			enabled: true,
			entries: new SvelteMap<string, SettingEntry>(),
			consentEntry: undefined,
			save: async () => {}
		}
	}) as Record<string, unknown>;
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
	expect(host.textContent).not.toContain(UNREAD);
	expect(host.querySelector('.bone')).not.toBeNull();

	refuse(new Error('down'));
	await vi.waitFor(() => {
		flushSync();
		expect(host.textContent).toContain(UNREAD);
	});
	expect(host.querySelector('.bone')).toBeNull();
});
