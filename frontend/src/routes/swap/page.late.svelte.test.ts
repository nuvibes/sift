// SPDX-License-Identifier: AGPL-3.0-or-later
/* An answer about one swap that comes once another is on screen: the open one keeps its own code,
 * its own buttons and its own words, and a refusal of the last one is still said. */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	at: null as unknown as { url: URL },
	show: vi.fn(),
	take: null as null | ((skipped: number[]) => void)
}));

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
/* The page's lists read the server; each has its own tests. */
for (const list of ['SwapRequests', 'SwapsRunning', 'SwapPartners', 'PastSwaps']) {
	vi.doMock(`$lib/components/swap/${list}.svelte`, async () => ({
		default: (await import('$lib/components/swap/Blank.test.svelte')).default
	}));
}
vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	const at = reactiveProps<{ url: URL }>({ url: new URL('http://sift.local/swap') });
	mocks.at = at;
	return {
		page: {
			state: {},
			get url() {
				return at.url;
			}
		}
	};
});
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
/* What is held is the page's own handling of the answer; the offer's screen has its own tests. */
vi.mock('$lib/components/swap/OfferScreen.svelte', () => ({
	default: (_anchor: unknown, props: { ontake: (skipped: number[]) => void }) => {
		mocks.take = props.ontake;
	}
}));

await import('$app/state');
const { api, ApiError } = await import('$lib/api/client');
const { words } = await import('$lib/design/testing.svelte');
const { SESSION } = await import('$lib/components/swap/samples');
const Page = (await import('./+page.svelte')).default;

interface Out {
	land: (answer: unknown) => void;
	refuse: (why: Error) => void;
}

let sessions: Record<string, unknown>;
let writes: Out[];
let drawn: ReturnType<typeof mount> | undefined;

const session = (id: string, over: Record<string, unknown> = {}) => ({
	...SESSION,
	id,
	code: `CODE${id}`,
	...over
});
const OFFER = { layout: 'whole', groups: [], held: [], everyone: [] };
const CUT_OFF = { state: 'cut_off', retry_at: 4_000_000_000 };

beforeEach(() => {
	mocks.show.mockReset();
	mocks.take = null;
	writes = [];
	sessions = { S1: session('S1'), S2: session('S2') };
	vi.spyOn(api, 'get').mockImplementation(((path: string) => {
		const id = path.split('/').at(-1)!;
		const found = sessions[id];
		if (found instanceof Promise) return found;
		return found ? Promise.resolve(structuredClone(found)) : new Promise(() => {});
	}) as never);
	for (const verb of ['post', 'put', 'del'] as const) {
		vi.spyOn(api, verb).mockImplementation(
			(() =>
				new Promise((land: (answer: unknown) => void, refuse: (why: Error) => void) => {
					writes.push({ land, refuse });
				})) as never
		);
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function go(id: string): Promise<void> {
	mocks.at.url = new URL(`http://sift.local/swap?session=${id}`);
	await settle();
}

async function open(): Promise<void> {
	await go('S1');
	drawn = mount(Page, { target: document.body });
	await settle();
}

function button(named: string): HTMLButtonElement {
	const found = [...document.querySelectorAll('button')].find((one) => words(one) === named);
	if (!found) throw new Error(`no button "${named}": ${words(document.body)}`);
	return found;
}

async function press(named: string): Promise<void> {
	button(named).click();
	await settle();
}

const said = () => words(document.body);

/** Each of the page's four writes: where the swap stands, the press, and its refusal in words. */
const ACTS: [string, Record<string, unknown>, () => Promise<void>][] = [
	['the codes', {}, () => press('They match')],
	[
		'what to take',
		{ state: 'offered', offer: OFFER },
		async () => {
			await press('They match');
			writes.pop()!.land(sessions.S1);
			await settle();
			mocks.take!([]);
			await settle();
		}
	],
	['Try again now', CUT_OFF, () => press('Try again now')],
	['End the Swap', CUT_OFF, () => press('End the Swap')]
];

describe.each(ACTS)('%s, answered for the swap just left', (_name, over, act) => {
	beforeEach(() => {
		sessions.S1 = session('S1', over);
	});

	it('leaves the open one on its own code, waiting to be compared', async () => {
		await open();
		await act();
		await go('S2');
		expect(said()).toContain('CODES2');
		writes.pop()!.land(session('S1', { state: 'transferring' }));
		await settle();
		expect(said()).toContain('CODES2');
		expect(button('They match').disabled).toBe(false);
	});

	it('says a refusal in a toast, not on the open one', async () => {
		await open();
		await act();
		await go('S2');
		writes.pop()!.refuse(new ApiError(409, 'That swap is over.'));
		await settle();
		expect(said()).not.toContain('That swap is over.');
		expect(mocks.show).toHaveBeenCalledWith('That swap is over.', {
			tone: 'error',
			failure: expect.anything()
		});
	});

	it("does not hold the open one's buttons, nor let them go mid-press", async () => {
		await open();
		await act();
		await go('S2');
		expect(button('They match').disabled).toBe(false);
		await press('They match');
		expect(button('They match').disabled).toBe(true);
		writes.shift()!.land(session('S1', { state: 'transferring' }));
		await settle();
		expect(button('They match').disabled).toBe(true);
	});
});

it('is still said on the page while its own swap is on screen', async () => {
	await open();
	await press('They match');
	writes[0].refuse(new ApiError(409, 'That swap is over.'));
	await settle();
	expect(said()).toContain('That swap is over.');
	expect(mocks.show).not.toHaveBeenCalled();
	expect(button('They match').disabled).toBe(false);
});

it('a swap that has gone does not take the open one off the screen', async () => {
	let refuse: (why: Error) => void = () => {};
	sessions.S1 = new Promise((_: unknown, no: (why: Error) => void) => (refuse = no));
	await open();
	await go('S2');
	refuse(new ApiError(404, 'Not found.'));
	await settle();
	expect(said()).toContain('CODES2');
	expect(said()).not.toContain("There's no such swap");
});

it('says a token pasted while cut off reached nothing, until the next dial', async () => {
	const missed = { role: 'guest', state: 'cut_off', retry_at: null, token_missed: true };
	sessions.S1 = session('S1', missed);
	sessions.S2 = session('S2', { ...missed, ...CUT_OFF, token_missed: false });
	await open();
	expect(said()).toContain("Ask for the token on the other person's screen, then paste it here");
	expect(button('Paste a new token').disabled).toBe(false);
	await go('S2');
	expect(said()).toContain(
		'Sift keeps trying to reconnect, and asks you for a new token if this takes more than a few minutes'
	);
	expect(said()).not.toContain("That token didn't work");
});

it('wraps the presses under a swap, so three of them never widen the panel past a phone', () => {
	const css = readFileSync(resolve('src/routes/swap/+page.svelte'), 'utf8');
	expect(/\n\t\.finish \{([^}]*)\}/.exec(css)?.[1]).toContain('flex-wrap: wrap;');
});
