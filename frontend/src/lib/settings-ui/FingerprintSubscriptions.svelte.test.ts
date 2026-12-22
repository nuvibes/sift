/* Settings > Faces: subscribing to a facial fingerprints file at an address, each row naming its
 * host alone, a failing one saying why and what it kept, and Remove asking keep or take out. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const held = vi.hoisted(() => ({
	list: vi.fn(),
	subscribe: vi.fn(),
	pause: vi.fn(),
	check: vi.fn(),
	unsubscribe: vi.fn(),
	decided: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/people/fingerprint-subscriptions', () => ({
	subscriptions: held.list,
	subscribe: held.subscribe,
	pauseSubscription: held.pause,
	checkSubscription: held.check,
	unsubscribe: held.unsubscribe
}));
vi.mock('$lib/organize/organize.svelte', () => ({ decided: held.decided }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: held.show } }));

import FingerprintSubscriptions from './FingerprintSubscriptions.svelte';
import { FIRST_FEW } from '$lib/components/common/first-few';

const NIGHT = {
	id: 'sb',
	name: 'Night Shift',
	host: 'faces.example',
	paused: false,
	created_at: Date.now(),
	checked_at: Date.now(),
	outcome: 'refused' as const,
	said: "That file doesn't hold facial fingerprints. Choose a file another Sift library exported.",
	people: 12,
	fresh: 0,
	faces: 30,
	waiting: 4
};

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	held.list.mockResolvedValue([NIGHT]);
	held.unsubscribe.mockResolvedValue({ faces: 30, waiting: 4, decision_id: 'd1' });
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.clearAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 6; turn += 1) await tick();
	flushSync();
}

async function draw(enabled = true, onchanged = vi.fn()): Promise<HTMLElement> {
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FingerprintSubscriptions, {
		target: host,
		props: { enabled, switchLabel: 'Recognize faces', onchanged }
	}) as Record<string, unknown>;
	await settle();
	return host;
}

function pressNamed(root: ParentNode, words: string): HTMLButtonElement {
	const button = [...root.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.textContent?.trim() === words
	);
	if (!button) throw new Error(`no ${words} press`);
	return button;
}

it('names the host alone, and a failing one says why and keeps what it had', async () => {
	const host = await draw();

	expect(host.textContent).toContain('Night Shift');
	expect(host.textContent).toContain('faces.example \u00b7 12 people');
	expect(host.textContent).toContain(
		"That file doesn't hold facial fingerprints. Choose a file another Sift library exported. Sift kept the 12 people from this subscription's last file."
	);
	expect(host.textContent).toContain('sends nothing about your library');
});

it('says why nothing is asked while recognition is off, and Check now waits for it', async () => {
	const host = await draw(false);

	expect(host.textContent).toContain(
		'Sift checks these addresses only while Recognize faces is on.'
	);
	expect(pressNamed(host, 'Check now').disabled).toBe(true);
});

it('removes keeping what it brought unless the switch is turned on', async () => {
	const onchanged = vi.fn();
	const host = await draw(true, onchanged);

	pressNamed(host, 'Remove').click();
	await settle();
	const open = document.body.querySelector<HTMLElement>('[role="alertdialog"], [role="dialog"]');
	if (!open) throw new Error('the confirm did not open');
	expect(open.textContent).toContain(
		"Sift stops checking the subscription's address, and the people the subscription added stay."
	);
	expect(open.textContent).toContain(
		'Also remove what this subscription added: 30 faces added to People, 4 people waiting for a matching face'
	);
	pressNamed(open, 'Remove').click();
	await settle();

	expect(held.unsubscribe).toHaveBeenCalledWith('sb', true);
	expect(onchanged).not.toHaveBeenCalled();
});

it('shows the first few and a Show N more', async () => {
	held.list.mockResolvedValue(
		Array.from({ length: FIRST_FEW + 2 }, (_, index) => ({
			...NIGHT,
			id: `sb${index}`,
			name: `Set ${index}`
		}))
	);
	const host = await draw();

	expect(host.querySelectorAll('li')).toHaveLength(FIRST_FEW);
	pressNamed(host, 'Show 2 more').click();
	await settle();
	expect(host.querySelectorAll('li')).toHaveLength(FIRST_FEW + 2);
});

it("leaves a mistyped address to Sift's own answer, not the browser's", async () => {
	const host = await draw();

	// The browser's check of a `type="url"` field stops the submit before Sift is asked, and the
	// last answer stays on screen under an address it was never about.
	expect(host.querySelector<HTMLFormElement>('form.subscribe')?.noValidate).toBe(true);
});
