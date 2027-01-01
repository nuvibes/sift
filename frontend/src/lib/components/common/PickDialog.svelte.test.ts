import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount } from 'svelte';
import type { SvelteMap } from 'svelte/reactivity';
import { reactiveProps } from '$lib/design/testing.svelte';
import { ApiError } from '$lib/api/client';
import type { Choice } from './PickDialog.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import PickDialog from './PickDialog.svelte';
import { phoneWidth } from './phone-width.svelte';

const MEMORY = vi.hoisted(() => ({
	noted: vi.fn(),
	record: undefined as unknown as SvelteMap<string, { id: string; name: string }>
}));

vi.mock('$lib/search/frequent.svelte', async () => {
	const { SvelteMap } = await import('svelte/reactivity');
	MEMORY.record = new SvelteMap<string, { id: string; name: string }>();
	return {
		noteUse: (kind: string, choice: { id: string; name: string }) => {
			MEMORY.noted(kind, choice);
			MEMORY.record.set(choice.id, choice);
		},
		recallPicks: () => Promise.resolve(),
		remembered: () => [...MEMORY.record.values()],
		PICK_PAGE: 60
	};
});

function remembers(...held: { id: string; name: string }[]): void {
	MEMORY.record.clear();
	for (const one of held) MEMORY.record.set(one.id, one);
}

let host: HTMLElement;

afterEach(() => {
	host?.remove();
	toasts.clear();
	document.body.innerHTML = '';
});

const CHOICES = [
	{ id: 'a', name: 'Alice' },
	{ id: 'b', name: 'Bianca' },
	{ id: 'c', name: 'Carol' }
];

function open(props: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);

	const reactive = reactiveProps({
		open: true,
		title: 'Assign 3 files to a person',
		subject: 'This files them under everyone you tick.',
		choices: CHOICES,
		confirmLabel: (many: number) => (many === 1 ? 'Assign this person' : `Assign these ${many}`),
		onpick: vi.fn(),
		...props
	});

	mount(PickDialog, { target: host, props: reactive });
	flushSync();
	return reactive;
}

function row(name: string): HTMLButtonElement {
	const found = [...document.querySelectorAll<HTMLButtonElement>('.rows button')].find((button) =>
		button.textContent?.includes(name)
	);
	if (!found) throw new Error(`no row called ${name}`);
	return found;
}

function confirm(): HTMLButtonElement {
	const found = document.querySelector<HTMLButtonElement>('.buttons .confirm');
	if (!found) throw new Error('the sheet has no confirm button');
	return found;
}

function press(button: HTMLElement) {
	button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
	flushSync();
}

function sheet(): Element {
	const all = document.querySelectorAll('.pick-sheet');
	const found = all[all.length - 1];
	if (!found) throw new Error('no sheet is open');
	return found;
}

function box(): HTMLInputElement {
	const found = document.querySelector<HTMLInputElement>('.pick-sheet input');
	if (!found) throw new Error('the sheet has no search box');
	return found;
}

function type(text: string) {
	const input = box();
	input.value = text;
	input.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function names(): string[] {
	return [...document.querySelectorAll('.rows .name')].map((one) => (one.textContent ?? '').trim());
}

function boxes(): string[] {
	return [...document.querySelectorAll('.rows .tick .box')].map((box) =>
		box.classList.contains('on') ? 'on' : box.classList.contains('partly') ? 'partly' : 'off'
	);
}

function pressed(): (string | null)[] {
	return [...document.querySelectorAll('.rows button')].map((button) =>
		button.getAttribute('aria-pressed')
	);
}

async function openMarked(
	already: Record<string, 'all' | 'some' | 'none'>,
	over: Record<string, unknown> = {}
) {
	const onunpick = vi.fn();
	const props = open({ already: () => Promise.resolve(already), onunpick, ...over });
	await vi.waitFor(() => expect(boxes()).not.toEqual(['off', 'off', 'off']));
	flushSync();
	return Object.assign(props, { onunpick });
}

describe('a row that cannot be chosen here', () => {
	it('says why on itself, wears the refused mark, and a press ticks nothing', () => {
		const props = open({
			choices: [
				...CHOICES,
				{ id: 'j', name: 'Julia', refused: 'Not included because lookups are off' }
			]
		});
		const julia = row('Julia');
		expect(julia.textContent).toContain('Not included because lookups are off');
		expect(julia.getAttribute('aria-disabled')).toBe('true');
		expect(julia.classList.contains('refused')).toBe(true);

		press(julia);
		press(row('Alice'));
		press(confirm());

		expect(props.onpick).toHaveBeenCalledWith([{ id: 'a', name: 'Alice' }]);
	});
});

describe('a row whose person Sift recognizes less surely', () => {
	it('says so under the name with the band, and is still chosen by a press', () => {
		const said = "Sift has only learned from 3 faces, so it's less accurate for this Person";
		const props = open({
			choices: [...CHOICES, { id: 'j', name: 'Julia', strength: { band: 'weak', said } }]
		});
		const julia = row('Julia');
		expect(julia.querySelector('.thin')?.textContent?.trim()).toBe(said);
		expect(julia.querySelector('.thin')?.getAttribute('data-band')).toBe('weak');
		expect(row('Alice').querySelector('.thin')).toBeNull();

		press(julia);
		press(confirm());

		expect(props.onpick).toHaveBeenCalledWith([
			{ id: 'j', name: 'Julia', strength: { band: 'weak', said } }
		]);
	});
});

describe('picking several', () => {
	it('does nothing to a row that is merely ticked', () => {
		const props = open();

		press(row('Alice'));

		expect(props.onpick).not.toHaveBeenCalled();
		expect(props.open).toBe(true);
	});

	it('hands over everything ticked, once', () => {
		const props = open();

		press(row('Alice'));
		press(row('Carol'));
		press(confirm());

		expect(props.onpick).toHaveBeenCalledTimes(1);
		expect(props.onpick).toHaveBeenCalledWith([
			{ id: 'a', name: 'Alice' },
			{ id: 'c', name: 'Carol' }
		]);
		expect(props.open).toBe(false);
	});

	it('lets a tick be taken back', () => {
		const props = open();

		press(row('Alice'));
		press(row('Bianca'));
		press(row('Alice'));
		press(confirm());

		expect(props.onpick).toHaveBeenCalledWith([{ id: 'b', name: 'Bianca' }]);
	});

	it('will not finish with nothing ticked', () => {
		const props = open();

		expect(confirm().disabled).toBe(true);
		press(confirm());

		expect(props.onpick).not.toHaveBeenCalled();
		expect(props.open).toBe(true);
	});

	it('says on the button how many it is about to act on', () => {
		open();
		press(row('Alice'));
		expect(confirm().textContent?.trim()).toBe('Assign this person');
		press(row('Bianca'));
		expect(confirm().textContent?.trim()).toBe('Assign these 2');
	});

	it('tells the caller BEFORE it closes', () => {
		let openWhenTold: unknown;
		const props = open({
			onpick: vi.fn(() => {
				openWhenTold = props.open;
			})
		});

		press(row('Alice'));
		press(confirm());

		expect(props.onpick).toHaveBeenCalledTimes(1);
		expect(openWhenTold).toBe(true);
		expect(props.open).toBe(false);
	});

	it('making one FINISHES the sheet, rather than leaving it waiting', async () => {
		const props = open({
			choices: [] as Choice[],
			createLabel: 'Create',
			oncreate: async (name: string) => {
				props.choices = [...(props.choices as Choice[]), { id: 'p9', name }];
				return { id: 'p9', name };
			}
		});

		const box = document.querySelector<HTMLInputElement>('.pick-sheet input');
		box!.value = 'Orla Fennimore';
		box!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();

		press(document.querySelector<HTMLButtonElement>('.make')!);
		await vi.waitFor(() => expect(props.onpick).toHaveBeenCalled());

		expect(props.onpick).toHaveBeenCalledWith([{ id: 'p9', name: 'Orla Fennimore' }]);
		expect(props.open).toBe(false);
	});

	it('sends the new one ONCE, though the store hands it back as well', async () => {
		const props = open({
			choices: [] as Choice[],
			createLabel: 'Create',
			oncreate: async (name: string) => {
				props.choices = [...(props.choices as Choice[]), { id: 'p9', name }];
				return { id: 'p9', name };
			}
		});

		const box = document.querySelector<HTMLInputElement>('.pick-sheet input');
		box!.value = 'Orla Fennimore';
		box!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();

		press(document.querySelector<HTMLButtonElement>('.make')!);
		await vi.waitFor(() => expect(props.onpick).toHaveBeenCalled());

		expect(props.onpick).toHaveBeenCalledTimes(1);
		expect((props.onpick as ReturnType<typeof vi.fn>).mock.calls[0][0]).toHaveLength(1);
	});

	it('brings what was already ticked along with the one just made', async () => {
		const props = open({
			choices: [{ id: 'c1', name: 'Alice' }] as Choice[],
			createLabel: 'Create',
			oncreate: async (name: string) => {
				props.choices = [...(props.choices as Choice[]), { id: 'p9', name }];
				return { id: 'p9', name };
			}
		});

		press(row('Alice'));
		const box = document.querySelector<HTMLInputElement>('.pick-sheet input');
		box!.value = 'Orla Fennimore';
		box!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();

		press(document.querySelector<HTMLButtonElement>('.make')!);
		await vi.waitFor(() => expect(props.onpick).toHaveBeenCalled());

		const sent = (props.onpick as ReturnType<typeof vi.fn>).mock.calls[0][0] as Choice[];
		expect(sent.map((one) => one.id).sort()).toEqual(['c1', 'p9']);
	});

	it('says so when making a new one is refused', async () => {
		const props = open({
			createLabel: 'Create',
			oncreate: vi.fn().mockRejectedValue(new ApiError(409, 'conflict', 'Alice already exists'))
		});

		const box = document.querySelector<HTMLInputElement>('.pick-sheet input');
		box!.value = 'Alice II';
		box!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();

		press(document.querySelector<HTMLButtonElement>('.make')!);
		await vi.waitFor(() => expect(toasts.items.length).toBe(1));

		expect(toasts.items[0].message).toBe('Alice already exists');
		expect(toasts.items[0].tone).toBe('error');
		expect(props.open).toBe(true);
		expect(box!.value).toBe('Alice II');
	});

	it('says something even when the refusal came with no reason', async () => {
		open({
			createLabel: 'Create',
			oncreate: vi.fn().mockRejectedValue(new Error('offline'))
		});

		const box = document.querySelector<HTMLInputElement>('.pick-sheet input');
		box!.value = 'Alice II';
		box!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();

		press(document.querySelector<HTMLButtonElement>('.make')!);
		await vi.waitFor(() => expect(toasts.items.length).toBe(1));

		expect(toasts.items[0].message).toBe("Alice II couldn't be created");
	});

	it('forgets what was ticked when it is opened again', () => {
		const props = open();
		press(row('Alice'));
		press(confirm());
		props.onpick = vi.fn();

		props.open = true;
		flushSync();

		expect(confirm().disabled).toBe(true);
	});
});

it('does not draw a row it made twice when the caller-s own list has caught up', async () => {
	const props = open({
		choices: [] as Choice[],
		createLabel: 'Create',
		oncreate: async (name: string) => {
			props.choices = [...(props.choices as Choice[]), { id: 'p9', name }];
			return { id: 'p9', name };
		}
	});

	const box = document.querySelector<HTMLInputElement>('.pick-sheet input');
	box!.value = 'Orla Fennimore';
	box!.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();

	press(document.querySelector<HTMLButtonElement>('.make')!);
	await vi.waitFor(() => expect(props.onpick).toHaveBeenCalled());

	props.open = true;
	flushSync();

	const named = [...document.querySelectorAll('.rows button')].filter((one) =>
		one.textContent?.includes('Orla Fennimore')
	);
	expect(named).toHaveLength(1);
});

describe('finding a choice the screen does not hold', () => {
	afterEach(() => {
		vi.useRealTimers();
	});

	it('waits for the typing to stop before it asks anybody', async () => {
		vi.useFakeTimers();
		const onsearch = vi.fn().mockResolvedValue([]);
		open({ onsearch });

		type('A');
		await vi.advanceTimersByTimeAsync(100);
		type('Am');
		await vi.advanceTimersByTimeAsync(100);
		type('Ame');
		await vi.advanceTimersByTimeAsync(100);

		expect(onsearch).not.toHaveBeenCalled();

		await vi.advanceTimersByTimeAsync(100);

		expect(onsearch).toHaveBeenCalledTimes(1);
		expect(onsearch).toHaveBeenCalledWith('Ame');
	});

	it('offers what came back, and it is a row like any other', async () => {
		const onsearch = vi.fn().mockResolvedValue([{ id: 'z', name: 'Amelia' }]);
		const onpick = vi.fn();
		open({ onsearch, onpick });

		type('Amelia');
		await vi.waitFor(() => expect(names()).toContain('Amelia'));
		press(row('Amelia'));
		press(confirm());

		expect(onpick).toHaveBeenCalledWith([{ id: 'z', name: 'Amelia' }]);
	});

	it('never draws a name the screen already holds twice', async () => {
		const onsearch = vi.fn().mockResolvedValue([
			{ id: 'a', name: 'Alice' },
			{ id: 'z', name: 'Amelia' }
		]);
		open({ onsearch });

		type('A');
		await vi.waitFor(() => expect(names()).toContain('Amelia'));

		expect(names().filter((name) => name === 'Alice')).toHaveLength(1);
	});

	it('drops an answer to a question that has already been replaced', async () => {
		let slow: (rows: Choice[]) => void = () => {};
		const onsearch = vi
			.fn()
			.mockImplementationOnce(
				() =>
					new Promise<Choice[]>((resolve) => {
						slow = resolve;
					})
			)
			.mockResolvedValueOnce([{ id: 'n', name: 'Nadia' }]);
		open({ onsearch });

		type('Al');
		await vi.waitFor(() => expect(onsearch).toHaveBeenCalledTimes(1));
		type('Nadia');
		await vi.waitFor(() => expect(onsearch).toHaveBeenCalledTimes(2));
		await vi.waitFor(() => expect(names()).toContain('Nadia'));

		slow([{ id: 'x', name: 'Alfred' }]);
		await Promise.resolve();
		flushSync();

		expect(names()).not.toContain('Alfred');
		expect(names()).toContain('Nadia');
	});

	it('asks nobody at all when the box is emptied', async () => {
		const onsearch = vi.fn().mockResolvedValue([{ id: 'z', name: 'Amelia' }]);
		open({ onsearch });

		type('Amelia');
		await vi.waitFor(() => expect(names()).toContain('Amelia'));
		type('');
		flushSync();

		expect(onsearch).toHaveBeenCalledTimes(1);
		expect(names()).not.toContain('Amelia');
	});
});

describe('what the files are ALREADY on', () => {
	beforeEach(() => {
		MEMORY.noted.mockClear();
		remembers();
	});

	it('ticks a row every file is on, and half-ticks one only some are', async () => {
		await openMarked({ a: 'all', b: 'some' });

		expect(names()).toEqual(['Alice', 'Bianca', 'Carol']);
		expect(boxes()).toEqual(['on', 'partly', 'off']);
		expect(pressed()).toEqual(['true', 'mixed', 'false']);
	});

	it('gives the half tick a label, and the other two none', async () => {
		await openMarked({ a: 'all', b: 'some' });

		const labelled = [...document.querySelectorAll('.rows .tick')].map((tick) =>
			tick.querySelector('.box')?.parentElement?.classList.contains('target') ? 'labelled' : null
		);
		expect(labelled).toEqual([null, 'labelled', null]);
	});

	it('draws no marks at all where the caller cannot take anything off', async () => {
		open({ already: () => Promise.resolve({ a: 'all' }) });
		await Promise.resolve();
		flushSync();

		expect(boxes()).toEqual(['off', 'off', 'off']);
		expect(pressed()).toEqual(['false', 'false', 'false']);
	});

	it('offers nothing to do until something has actually changed', async () => {
		await openMarked({ a: 'all' });

		expect(confirm().disabled).toBe(true);
	});

	it('takes the files off a row whose full tick is cleared', async () => {
		const props = await openMarked({ a: 'all' });

		press(row('Alice'));
		expect(boxes()).toEqual(['off', 'off', 'off']);
		expect(confirm().disabled).toBe(false);

		press(confirm());
		expect(props.onpick).not.toHaveBeenCalled();
		expect(props.onunpick).toHaveBeenCalledWith([{ id: 'a', name: 'Alice' }]);
	});

	it('puts them all on a row only some are on, rather than taking the rest off', async () => {
		const props = await openMarked({ b: 'some' });

		press(row('Bianca'));
		expect(boxes()).toEqual(['off', 'on', 'off']);

		press(confirm());
		expect(props.onpick).toHaveBeenCalledWith([{ id: 'b', name: 'Bianca' }]);
		expect(props.onunpick).not.toHaveBeenCalled();
	});

	it('sends both halves in one finish, and the words on the button say both', async () => {
		const confirmLabel = vi.fn((on: number, off: number) => `on ${on} off ${off}`);
		const props = await openMarked({ a: 'all' }, { confirmLabel });

		press(row('Alice'));
		press(row('Carol'));

		expect(confirm().textContent?.trim()).toBe('on 1 off 1');

		press(confirm());
		expect(props.onpick).toHaveBeenCalledWith([{ id: 'c', name: 'Carol' }]);
		expect(props.onunpick).toHaveBeenCalledWith([{ id: 'a', name: 'Alice' }]);
	});

	it('forgets the marks between sittings, so a stale answer is never drawn', async () => {
		const props = await openMarked({ a: 'all' });

		props.open = false;
		flushSync();
		props.open = true;
		flushSync();

		expect(boxes()).toEqual(['off', 'off', 'off']);
	});
});

describe('the memory of what this account reaches for', () => {
	beforeEach(() => {
		MEMORY.noted.mockClear();
		remembers();
	});

	it('records a pick the moment the row is pressed, not when the sheet is finished', () => {
		open({ kind: 'person' });

		press(row('Carol'));

		expect(MEMORY.noted).toHaveBeenCalledWith('person', { id: 'c', name: 'Carol' });
	});

	it('records a row whose tick is cleared as well', async () => {
		await openMarked({ a: 'all' }, { kind: 'tag' });

		press(row('Alice'));

		expect(MEMORY.noted).toHaveBeenCalledWith('tag', { id: 'a', name: 'Alice' });
	});

	it('records nothing at all where the caller named no kind', () => {
		open();

		press(row('Carol'));

		expect(MEMORY.noted).not.toHaveBeenCalled();
	});

	it('puts what was reached for in front, and loses nothing behind it', () => {
		remembers({ id: 'c', name: 'Carol' }, { id: 'b', name: 'Bianca' });
		open({ kind: 'person' });

		expect(names()).toEqual(['Carol', 'Bianca', 'Alice']);
	});

	it('draws the tail alphabetically for a kind, whatever order the caller held it in', () => {
		remembers({ id: 'z', name: 'Zelda' });
		open({
			kind: 'person',
			choices: [
				{ id: 'c', name: 'Carol' },
				{ id: 'b', name: 'bianca' },
				{ id: 'z', name: 'Zelda' },
				{ id: 'a', name: 'Alice' }
			]
		});

		expect(names()).toEqual(['Zelda', 'Alice', 'bianca', 'Carol']);
		const marked = [...document.querySelectorAll('li button')]
			.filter((row) => row.querySelector('[aria-label="Chosen recently"]'))
			.map((row) => row.querySelector('.name')?.textContent?.trim());
		expect(marked).toEqual(['Zelda']);
	});

	it('leaves the order alone for a caller with no kind', () => {
		remembers({ id: 'c', name: 'Carol' });
		open();

		expect(names()).toEqual(['Alice', 'Bianca', 'Carol']);
	});
});

describe('a press is not a new opening', () => {
	beforeEach(() => {
		MEMORY.noted.mockClear();
		remembers();
	});

	it('keeps the tick, the typed narrowing and the confirm', () => {
		open({ kind: 'person' });

		type('Car');
		expect(names()).toEqual(['Carol']);

		press(row('Carol'));

		expect(boxes()).toEqual(['on']);
		expect(box().value).toBe('Car');
		expect(confirm().disabled).toBe(false);
	});

	it('keeps what the files were found to be already on', async () => {
		await openMarked({ a: 'all' }, { kind: 'tag' });

		press(row('Bianca'));

		expect(boxes()).toEqual(['on', 'on', 'off']);
	});
});

describe('the ceiling on a long list', () => {
	const MANY = Array.from({ length: 65 }, (_, at) => ({
		id: `p${at}`,
		name: `Person ${String(at).padStart(2, '0')}`
	}));

	it('draws one page of rows and says how many it is not showing', () => {
		open({ choices: MANY });

		expect(document.querySelectorAll('.rows button')).toHaveLength(60);
		expect(document.querySelector('.rest')?.textContent?.trim()).toBe('5 more. Type to filter');
	});

	it('says nothing about a ceiling a list never reaches', () => {
		open();

		expect(document.querySelectorAll('.rows button')).toHaveLength(3);
		expect(document.querySelector('.rest')).toBeNull();
	});
});

describe('the picture on a row', () => {
	beforeEach(() => {
		remembers();
	});

	it('draws the one the caller resolved, without asking for it', () => {
		open({
			kind: 'person',
			choices: [
				{ id: 'a', name: 'Alice', picture: { src: '/api/people/a/cover' } },
				{ id: 'b', name: 'Bianca', picture: { src: '/api/people/b/cover' } }
			]
		});

		const faces = [...document.querySelectorAll('.rows button > .face img')].map((one) =>
			one.getAttribute('src')
		);
		expect(faces).toEqual(['/api/people/a/cover', '/api/people/b/cover']);
	});

	it('falls back to the letter, which is how a tag row lines up with the rest', () => {
		open({ kind: 'tag' });

		const letters = [...document.querySelectorAll('.rows button > .face')].map((one) =>
			one.textContent?.trim()
		);
		expect(letters).toEqual(['A', 'B', 'C']);
		expect(document.querySelectorAll('.rows button > .face img')).toHaveLength(0);
	});

	it('leaves the column off a list that is not one of the kinds the app draws walls of', () => {
		open();

		expect(document.querySelectorAll('.rows button > .face')).toHaveLength(0);
		expect(document.querySelectorAll('.rows button')).toHaveLength(3);
	});
});

describe('one answer only', () => {
	it('MOVES the tick rather than adding to it, and hands over the one row', () => {
		const picked = vi.fn();
		open({ single: true, onpick: picked });

		press(row('Alice'));
		press(row('Carol'));

		expect(row('Alice').getAttribute('aria-pressed')).toBe('false');
		expect(row('Carol').getAttribute('aria-pressed')).toBe('true');

		press(confirm());
		expect(picked).toHaveBeenCalledWith([{ id: 'c', name: 'Carol' }]);
	});

	it('opens on the row the caller preferred, ready to confirm without a press', () => {
		const picked = vi.fn();
		open({ single: true, preset: 'b', onpick: picked });

		expect(row('Bianca').getAttribute('aria-pressed')).toBe('true');

		press(confirm());
		expect(picked).toHaveBeenCalledWith([{ id: 'b', name: 'Bianca' }]);
	});
});

it('draws a face on rows that arrived with one, whether or not the list has a memory behind it', () => {
	open({
		kind: undefined,
		choices: [
			{ id: 'a', name: 'Alice', picture: { src: '/api/people/a/cover' } },
			{ id: 'b', name: 'Bianca' }
		]
	});

	expect(sheet().querySelectorAll('button > .face')).toHaveLength(2);
});

it('leaves the rows plain when nothing was given a picture', () => {
	open({ kind: undefined });
	expect(sheet().querySelectorAll('button > .face')).toHaveLength(0);
});

describe('the box at the top of the sheet', () => {
	function escape(): void {
		box().dispatchEvent(
			new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
		);
		flushSync();
	}

	it('wears the cross while there is something to empty', () => {
		open();
		expect(sheet().querySelector('button.field-clear')).toBeNull();
		type('Bi');
		expect(sheet().querySelector('button.field-clear')).not.toBeNull();
	});

	it('empties the box on the first Escape and closes the sheet on the second', () => {
		const props = open();
		type('Bi');
		expect(document.querySelectorAll('.rows button')).toHaveLength(1);

		escape();
		expect(box().value).toBe('');
		expect(document.querySelectorAll('.rows button')).toHaveLength(3);
		expect(props.open).toBe(true);

		escape();
		expect(props.open).toBe(false);
	});
});

describe('a choice at the head that changes what a tick means', () => {
	it('is drawn above the box, and moving it starts the sheet over with the ticks asked again', async () => {
		let ticked: Record<string, 'all' | 'some' | 'none'> = { a: 'all', b: 'all', c: 'all' };
		const props = await openMarked(ticked, {
			already: () => Promise.resolve(ticked),
			restart: 'except',
			head: createRawSnippet(() => ({ render: () => '<p class="way">Who goes in</p>' }))
		});
		expect(sheet().querySelector('.head .way')?.textContent).toBe('Who goes in');
		expect(boxes()).toEqual(['on', 'on', 'on']);
		press(row('Bianca'));
		type('Car');

		ticked = {};
		(props as Record<string, unknown>).restart = 'only';
		flushSync();
		await vi.waitFor(() => expect(boxes()).toEqual(['off', 'off', 'off']));

		expect(box().value).toBe('');
		expect(confirm().disabled).toBe(true);
	});
});

describe('where the focus lands', () => {
	const settled = () => new Promise((done) => setTimeout(done, 20));

	it('is the search box, and on a phone the sheet, whose list a keyboard would cover', async () => {
		open();
		await settled();
		expect(document.activeElement).toBe(document.querySelector('.pick-box input'));
		document.body.innerHTML = '';

		phoneWidth.yes = true;
		try {
			open();
			await settled();
			expect(document.activeElement).toBe(document.querySelector('.pick-sheet'));
		} finally {
			phoneWidth.yes = false;
		}
	});
});
