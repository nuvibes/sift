// SPDX-License-Identifier: AGPL-3.0-or-later
/* The tasks above the queue: a pass opened to its parts, held and canceled one part at a time, the
   way from a state to what it is about, and every row as a card on a phone. */
import { record } from './testing-records';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ press: vi.fn() }));
vi.mock('./tasks.svelte', async (real) => ({
	...(await real<typeof import('./tasks.svelte')>()),
	pressTasks: mocks.press
}));

import { Panel } from '$lib/components/common';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';
import { drilldown } from '$lib/settings-ui/drilldown.svelte';
import ActivitySummary from './ActivitySummary.svelte';
import type { ChoreView, Pass, PassPart } from './family';
import type { Queue } from './queue.svelte';

const refresh = vi.fn();
const onshowfailed = vi.fn();
const onpause = vi.fn(async () => undefined);
const oncancelpass = vi.fn();

let host: HTMLElement;
let drawn: Record<string, unknown>[] = [];

function part(more: Partial<PassPart> = {}): PassPart {
	return {
		type: 'faces',
		off: false,
		paused: false,
		label: 'Files looked at for faces',
		progress: 30,
		count: '30 of 100',
		...more
	};
}

function pass(more: Partial<Pass> = {}): Pass {
	return {
		id: 'generate',
		title: 'Generate',
		now: 'In progress',
		tone: 'accent',
		hint: 'This task is working through your files now.',
		record: record({ state: 'working' }),
		when: 'About 2 hours',
		aside: null,
		pace: null,
		settingLink: false,
		progress: 40,
		done: '40 of 100',
		parts: [],
		task: 'generate',
		runs: [],
		paused: false,
		moving: true,
		why: null,
		leftOut: 0,
		leftOutOf: [],
		waitingFor: [],
		...more
	};
}

function chore(more: Partial<ChoreView> = {}): ChoreView {
	return {
		id: 'duplicates',
		title: 'Find duplicates',
		now: 'Up to date',
		tone: 'good',
		hint: 'This task is up to date.',
		record: record(),
		when: '',
		last: 'Finished 2 hours ago',
		why: null,
		task: 'duplicates',
		...more
	};
}

function draw(queues: Pass[], chored: ChoreView[] = []): void {
	drawn.push(
		mount(ActivitySummary, {
			target: host,
			props: {
				queue: { refresh } as unknown as Queue,
				queues,
				chored,
				compact: false,
				onshowfailed,
				onpause,
				oncancelpass
			}
		}) as Record<string, unknown>
	);
	flushSync();
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

const named = (label: string) => host.querySelector<HTMLElement>(`[aria-label="${label}"]`);
const facts = (card: HTMLElement) => [...card.querySelectorAll('.card-facts > *')].map(words);
const titles = () => [...host.querySelectorAll('.pass-title')].map(words);

function press(label: string, within: ParentNode = host): void {
	const found = [...within.querySelectorAll<HTMLElement>('button')].find(
		(one) => words(one) === label
	);
	if (!found) throw new Error(`nothing to press says ${label}`);
	found.click();
	flushSync();
}

/** Open a card's three dots, and read the rows of the sheet they open. */
function choices(card: HTMLElement): string[] {
	const dots = card.querySelector<HTMLElement>('[aria-label^="More for "]')!;
	dots.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	return [...document.querySelectorAll('[role="menuitem"]')].map(words);
}

function choose(label: string): void {
	const rows = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
	rows.find((one) => words(one) === label)!.click();
	flushSync();
}

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	for (const one of drawn) await unmount(one, { outro: false });
	drawn = [];
	drilldown.close();
	phoneWidth.yes = false;
	document.body.innerHTML = '';
	vi.clearAllMocks();
});

describe('a pass of several parts', () => {
	const several = pass({
		id: 'identify',
		title: 'Identify',
		parts: [part(), part({ type: 'marks', label: 'Files read for watermarks', paused: true })]
	});

	it('opens to its parts from its arrow, each with its own count, and shuts again', () => {
		draw([several]);
		expect(titles()).toEqual(['Identify']);
		const arrow = () => host.querySelector<HTMLElement>('.disclose button[aria-expanded]')!;
		expect(arrow().getAttribute('aria-label')).toContain('the parts of Identify');
		arrow().click();
		flushSync();
		expect(titles()).toEqual([
			'Identify',
			'Files looked at for faces',
			'Files read for watermarks'
		]);
		expect(named('Files looked at for faces: 30 of 100')?.getAttribute('aria-valuenow')).toBe('30');
		expect(arrow().getAttribute('aria-expanded')).toBe('true');
		arrow().click();
		flushSync();
		expect(titles()).toEqual(['Identify']);
	});

	it('is always open on a phone, a card for each part, held and canceled on its own', () => {
		phoneWidth.yes = true;
		draw([several]);
		expect(host.querySelector('.disclose button[aria-expanded]')).toBeNull();
		const cards = [...host.querySelectorAll<HTMLElement>('.card')];
		expect(cards).toHaveLength(3);
		expect(words(cards[1].querySelector('.card-facts'))).toBe('30 of 100');
		expect(cards[1].querySelector('[role="progressbar"]')?.getAttribute('aria-valuenow')).toBe(
			'30'
		);

		choices(cards[1]);
		choose('Pause');
		choices(cards[2]);
		choose('Resume');
		expect(onpause.mock.calls).toEqual([
			[{ type: 'faces' }, true, 'Files looked at for faces'],
			[{ type: 'marks' }, false, 'Files read for watermarks']
		]);
		choices(cards[1]);
		choose('Cancel');
		expect(oncancelpass).toHaveBeenCalledExactlyOnceWith(
			{ type: 'faces' },
			'Files looked at for faces'
		);
	});
});

describe('a row as a card on a phone', () => {
	beforeEach(() => {
		phoneWidth.yes = true;
	});

	it('says everything the columns say of a pass, what sets its pace last', () => {
		draw([pass({ pace: 'Slower while you watch' })]);
		const card = host.querySelector<HTMLElement>('.card')!;
		expect(words(card.querySelector('.card-head .pass-title'))).toBe('Generate');
		expect(card.querySelector('[aria-label="Generate: 40 of 100"]')).not.toBeNull();
		expect(facts(card)).toEqual(['40 of 100', 'About 2 hours', 'In progress']);
		expect(words(card.lastElementChild)).toBe('Slower while you watch');
		expect(choices(card)).toEqual(['Run now', 'Pause', 'Cancel']);
		choose('Pause');
		expect(onpause).toHaveBeenCalledExactlyOnceWith({ family: 'generate' }, true, 'Generate');
	});

	it('says of another task how its last run went, with no bar and nothing to pause', async () => {
		draw([], [chore()]);
		const card = host.querySelector<HTMLElement>('.card')!;
		expect(facts(card)).toEqual(['Last run: Finished 2 hours ago', '', 'Up to date']);
		expect(card.querySelector('[role="progressbar"]')).toBeNull();
		expect(choices(card)).toEqual(['Run now']);
		choose('Run now');
		await settle();
		expect(mocks.press).toHaveBeenCalledExactlyOnceWith([{ task: 'duplicates' }], 'now');
		expect(refresh).toHaveBeenCalledTimes(1);
	});

	it('says its state once, in the chip', () => {
		const done = {
			now: 'Up to date',
			tone: 'good',
			done: 'Up to date',
			when: 'Up to date.'
		} as const;
		draw([pass(done)]);
		expect(facts(host.querySelector<HTMLElement>('.card')!)).toEqual(['', '', 'Up to date']);
	});

	it("keeps a part's own presses behind its own dots", () => {
		draw([pass({ parts: [part(), part({ type: 'marks', label: 'Marks', paused: true })] })]);
		const cards = [...host.querySelectorAll<HTMLElement>('.card')];
		expect(choices(cards[2])).toEqual(['Resume', 'Cancel']);
		choose('Cancel');
		expect(oncancelpass).toHaveBeenCalledExactlyOnceWith({ type: 'marks' }, 'Marks');
	});

	it('draws no dots on a card with nothing to press', () => {
		draw([], [chore({ task: null })]);
		expect(host.querySelector('.card button[aria-haspopup]')).toBeNull();
	});
});

it('says what sets the pace on a line of its own under the row', () => {
	draw([pass({ pace: 'Slower while you watch' }), pass({ id: 'scan', title: 'Scan' })]);
	expect([...host.querySelectorAll('.pass-pace')].map(words)).toEqual(['Slower while you watch']);
	expect(host.querySelector('.card')).toBeNull();
});

it('says a sentence under the row in columns, and after the time on a card', () => {
	const waits = { when: 'About 2 hours', aside: '42 more wait until their own task runs.' };
	draw([pass(waits)]);
	expect(words(host.querySelector('.pass-eta'))).toBe('About 2 hours');
	expect(words(host.querySelector('.pass-pace'))).toBe(waits.aside);
	phoneWidth.yes = true;
	flushSync();
	expect(words(host.querySelector('.card .pass-eta'))).toBe(`About 2 hours. ${waits.aside}`);
	expect(host.querySelector('.card .pass-pace')).toBeNull();
});

describe('a run that failed', () => {
	it('opens the failed runs from the state of a pass', () => {
		draw([pass({ now: '2 failed', tone: 'warn', moving: false, why: 'The disk is full.' })]);
		press('2 failed');
		expect(onshowfailed).toHaveBeenCalledTimes(1);
	});

	it('opens the failed runs from the last run of another task, never from its state', () => {
		draw([], [chore({ now: 'Failed', tone: 'warn', last: 'Failed today', why: 'No space.' })]);
		expect([...host.querySelectorAll('.now-cell button')]).toHaveLength(0);
		press('Failed today');
		expect(onshowfailed).toHaveBeenCalledTimes(1);
	});
});

describe('a pass waiting for library folders', () => {
	const waits = (...waitingFor: Pass['waitingFor']) =>
		pass({ now: 'Waiting for a folder', tone: 'warn', moving: false, waitingFor });

	it('links the one folder it waits for', () => {
		draw([waits({ id: 'f1', name: 'holiday' })]);
		const link = host.querySelector<HTMLAnchorElement>('a.waiting-for')!;
		expect(link.getAttribute('href')).toContain('f1');
		expect(words(link)).toBe('Waiting for a folder');
	});

	it('only says so where that folder was never scanned, as nothing is there to open', () => {
		draw([waits({ id: null, name: 'holiday' })]);
		expect(words(host.querySelector('.now-cell'))).toBe('Waiting for a folder');
		expect(host.querySelector('.now-cell a, .now-cell button')).toBeNull();
	});

	it('lists several on a page of their own, the scanned ones as links', async () => {
		draw([waits({ id: 'f1', name: 'holiday' }, { id: null, name: 'attic' })]);
		press('Waiting for a folder');
		await settle();
		expect(drilldown.title).toBe("Library folders that don't answer");
		expect(drilldown.door).toBe('Folders');
		const page = document.body.appendChild(document.createElement('div'));
		drawn.push(
			mount(Panel, { target: page, props: { children: drilldown.body! } }) as Record<
				string,
				unknown
			>
		);
		flushSync();
		expect([...page.querySelectorAll('li')].map(words)).toEqual(['holiday', 'attic']);
		expect([...page.querySelectorAll('li a')].map(words)).toEqual(['holiday']);
	});
});

it('leads from a pass turned off to where it is turned on', () => {
	draw([
		pass({ now: 'Turned off', tone: 'plain', when: 'Turn on in Import tasks', settingLink: true })
	]);
	const link = host.querySelector<HTMLAnchorElement>('.pass-eta a')!;
	expect(words(link)).toBe('Turn on in Import tasks');
	expect(link.getAttribute('href')).toBe('/settings/tasks');
});

it.each([
	['Turned off', 'plain', 'This task is turned off and does nothing until you turn it on.'],
	['Blocked', 'warn', 'This task is held up. The reason is shown next to this status.'],
	['Waiting for quiet hours', 'warn', 'This task is held up for the reason this status gives.']
] as const)('explains the state %s when it is pointed at', async (now, tone, sentence) => {
	draw([pass({ now, tone, hint: sentence, moving: false })]);
	host
		.querySelector('.now-cell .badge')!
		.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	const bubble = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector('[role="tooltip"]');
		if (!found) throw new Error('nothing explains it yet');
		return found;
	});
	expect(words(bubble.querySelector('.heading'))).toBe(now);
	expect(words(bubble)).toContain(sentence);
});
