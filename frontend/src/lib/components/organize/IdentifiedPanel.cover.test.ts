/* The people Sift can recognize when an answer is refused, when a search finds nobody, and picked
 * by a held press or taken back by the keys. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { goto } from '$app/navigation';
import { words } from '$lib/design/testing.svelte';
import { answered } from '$lib/organize/organize.svelte';
import type { IdentifiedPerson } from '$lib/people/faces.svelte';
import StartersProbe from './StartersProbe.test.svelte';

const mocks = vi.hoisted(() => ({
	at: { url: new URL('http://sift.test/organize/known-people') },
	identifiedPeople: vi.fn(),
	confirmMatches: vi.fn(),
	confirmLookAlikes: vi.fn(),
	referenceStrengths: vi.fn(),
	recognitionOf: vi.fn(),
	show: vi.fn()
}));

vi.mock('$app/state', () => ({
	page: {
		params: {},
		state: {},
		get url() {
			return mocks.at.url;
		}
	},
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$lib/people/faces.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/people/faces.svelte')>()),
	identifiedPeople: mocks.identifiedPeople,
	confirmMatches: mocks.confirmMatches,
	confirmLookAlikes: mocks.confirmLookAlikes,
	referenceStrengths: mocks.referenceStrengths,
	recognitionOf: mocks.recognitionOf
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

const REFUSED = "Those faces couldn't be confirmed";

function person(id: string, name: string, over: Partial<IdentifiedPerson> = {}): IdentifiedPerson {
	return {
		person_id: id,
		person_name: name,
		size: 20,
		waiting: 3,
		matched: 0,
		confirmed: 0,
		surest: 0.9,
		faces: [{ track_id: `${id}-face`, asset_id: 'a1', started_ms: 0, ended_ms: 0 }],
		...over
	} as IdentifiedPerson;
}

const BRYN = person('p1', 'Bryn Calloway');
const ESME = person('p2', 'Esme Wrenfield', { waiting: 4 });

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.at.url = new URL('http://sift.test/organize/known-people');
	mocks.referenceStrengths.mockResolvedValue(null);
	mocks.recognitionOf.mockResolvedValue(null);
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (drawn) void unmount(drawn, { outro: false });
	drawn = null;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) await tick();
	flushSync();
}

async function shown(...people: IdentifiedPerson[]) {
	mocks.identifiedPeople.mockResolvedValue({ people, total: people.length, offset: 0 });
	drawn = mount(StartersProbe, { target: host }) as Record<string, unknown>;
	flushSync();
	await settle();
}

const cards = () => [...host.querySelectorAll<HTMLElement>('.wall > li')];
const bar = () => document.querySelector<HTMLElement>('[role="region"][aria-label="Selection"]');

async function press(inside: Element | null | undefined, label: string) {
	const found = [...(inside?.querySelectorAll<HTMLButtonElement>('button') ?? [])].find(
		(one) => words(one) === label
	);
	expect(found, `no button says ${label}`).toBeTruthy();
	found?.click();
	await settle();
}

function pick(at: number) {
	cards()
		[at].querySelector('a')
		?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }));
	flushSync();
}

function key(init: KeyboardEventInit): KeyboardEvent {
	const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
	document.body.dispatchEvent(event);
	flushSync();
	return event;
}

describe('a Yes the server refuses', () => {
	it('says the faces waiting were not confirmed, and may be pressed again', async () => {
		mocks.confirmLookAlikes.mockRejectedValueOnce(new Error('refused'));
		mocks.confirmLookAlikes.mockResolvedValue({ changed: 3 });
		await shown(BRYN);

		await press(cards()[0], 'Yes (3)');
		expect(mocks.show.mock.calls).toEqual([[REFUSED, { tone: 'error' }]]);
		expect(mocks.identifiedPeople).toHaveBeenCalledTimes(1);

		await press(cards()[0], 'Yes (3)');
		expect(mocks.show).toHaveBeenLastCalledWith('Confirming 3 faces', { tone: 'success' });
	});

	it('says the same of the faces Sift recognized', async () => {
		mocks.confirmMatches.mockRejectedValue(new Error('refused'));
		await shown(person('p1', 'Bryn Calloway', { waiting: 0, matched: 8 }));

		await press(cards()[0], 'Yes (8)');

		expect(mocks.confirmMatches).toHaveBeenCalledWith('p1');
		expect(mocks.show.mock.calls).toEqual([[REFUSED, { tone: 'error' }]]);
		expect(words(cards()[0])).toContain('Yes (8)');
	});

	it('keeps everybody picked when it was over a selection', async () => {
		mocks.confirmLookAlikes.mockRejectedValue(new Error('refused'));
		await shown(BRYN, ESME);
		pick(0);
		pick(1);

		await press(bar(), 'Yes (7)');

		expect(mocks.show.mock.calls).toEqual([[REFUSED, { tone: 'error' }]]);
		expect(words(bar())).toContain('2 people');
		expect(words(bar())).toContain('Yes (7)');
	});
});

describe('picking people', () => {
	it('starts with a press held on the pictures, and not with one let go sooner', async () => {
		await shown(BRYN, ESME);
		vi.useFakeTimers();
		const pictures = cards()[1].querySelector('a');
		const pointer = (type: string) => {
			pictures?.dispatchEvent(
				new PointerEvent(type, { bubbles: true, cancelable: true, button: 0 })
			);
			flushSync();
		};

		pointer('pointerdown');
		await vi.advanceTimersByTimeAsync(200);
		pointer('pointerup');
		await vi.advanceTimersByTimeAsync(1000);
		flushSync();
		expect(bar()).toBeNull();

		pointer('pointerdown');
		await vi.advanceTimersByTimeAsync(400);
		flushSync();
		expect(words(bar())).toContain('1 person');
		expect(words(bar())).toContain('Yes (4)');
	});

	it('takes the last pick back with Ctrl+Z, gives it again, and lets go of it all on Escape', async () => {
		await shown(BRYN, ESME);
		pick(0);
		pick(1);
		expect(words(bar())).toContain('2 people');

		expect(key({ key: 'z', ctrlKey: true }).defaultPrevented).toBe(true);
		expect(words(bar())).toContain('1 person');
		key({ key: 'Z', ctrlKey: true, shiftKey: true });
		expect(words(bar())).toContain('2 people');

		expect(key({ key: 'x' }).defaultPrevented).toBe(false);
		expect(words(bar())).toContain('2 people');
		key({ key: 'Escape' });
		await vi.waitFor(() => {
			flushSync();
			expect(bar()).toBeNull();
		});
	});
});

describe('a wall with nobody on it', () => {
	it('names the words that found nobody', async () => {
		mocks.at.url = new URL('http://sift.test/organize/known-people?who=marram');
		await shown();

		expect(mocks.identifiedPeople).toHaveBeenCalledWith(expect.anything(), null, 'marram');
		expect(host.textContent).toContain('No people match "marram".');
		expect(host.textContent).not.toContain('Nobody identified yet');
	});

	it('says how people come to be here where nothing was searched for', async () => {
		await shown();

		expect(host.textContent).toContain('Nobody identified yet');
	});
});

it('puts the words typed in the box into the address', async () => {
	await shown(BRYN);
	const box = host.querySelector<HTMLInputElement>('.tabline input')!;

	box.value = 'marram';
	box.dispatchEvent(new InputEvent('input', { bubbles: true }));
	box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));

	expect(vi.mocked(goto).mock.calls).toEqual([
		['/organize/known-people?who=marram', { replace: true, reset: false }]
	]);
});

it('takes the strength meters down when they can no longer be read', async () => {
	mocks.referenceStrengths.mockResolvedValue({
		people: { p1: 13 },
		verdicts: { p1: 'good' },
		target: 20,
		floor: 5,
		strong: 10
	});
	await shown(BRYN);
	expect(host.querySelector('[role="meter"]')).not.toBeNull();

	mocks.referenceStrengths.mockRejectedValue(new Error('refused'));
	answered.changed();
	flushSync();
	await settle();

	expect(host.querySelector('[role="meter"]')).toBeNull();
	expect(cards()).toHaveLength(1);
});
