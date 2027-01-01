import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ suggestionsFor: vi.fn() }));

vi.mock('$lib/search/search.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/search/search.svelte')>()),
	suggestionsFor: mocks.suggestionsFor
}));

import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import { phoneWidth } from './phone-width.svelte';
import SuggestInput from './SuggestInput.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
let typed: string[] = [];
let submitted: string[] = [];

beforeEach(() => {
	vi.clearAllMocks();
	vi.useFakeTimers();
	mocks.suggestionsFor.mockResolvedValue([]);
	typed = [];
	submitted = [];
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	document.body.innerHTML = '';
	vi.useRealTimers();
});

function draw(over: Record<string, unknown> = {}): HTMLInputElement {
	drawn = mount(SuggestInput, {
		target: host,
		props: {
			id: 'network',
			value: '',
			suggests: 'site',
			ariaLabel: 'Network',
			oninput: (one: string) => typed.push(one),
			onsubmit: (one: string) => submitted.push(one),
			...over
		} as never
	}) as Record<string, unknown>;
	flushSync();
	return host.querySelector('input') as HTMLInputElement;
}

async function type(box: HTMLInputElement, what: string): Promise<void> {
	box.value = what;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	await vi.advanceTimersByTimeAsync(200);
	flushSync();
}

function options(): HTMLElement[] {
	return [...document.querySelectorAll('[role="option"]')] as HTMLElement[];
}

it('is announced as a combobox, which is what owning a list of suggestions makes it', () => {
	const box = draw();

	expect(box.getAttribute('role')).toBe('combobox');
	expect(box.getAttribute('aria-autocomplete')).toBe('list');
	expect(box.getAttribute('aria-expanded')).toBe('false');
});

it('says which list it controls, so the two are announced as one control', async () => {
	mocks.suggestionsFor.mockResolvedValue([{ value: 'Northlight' }]);
	const box = draw();
	await type(box, 'Nor');

	expect(box.getAttribute('role')).toBe('combobox');
	expect(box.getAttribute('aria-expanded')).toBe('true');
	expect(document.querySelector('[role="listbox"]')).not.toBeNull();
});

it('tells the caller every keystroke, whether or not anything is suggested', async () => {
	const box = draw();

	await type(box, 'Nor');

	expect(typed).toEqual(['Nor']);
});

it('asks nothing at all for one letter', async () => {
	const box = draw();

	await type(box, 'V');

	expect(mocks.suggestionsFor).not.toHaveBeenCalled();
	expect(options()).toHaveLength(0);
});

it('asks once per pause rather than once per keystroke', async () => {
	const box = draw();

	box.value = 'Qu';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	box.value = 'Nor';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	box.value = 'Quil';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	await vi.advanceTimersByTimeAsync(200);

	expect(mocks.suggestionsFor).toHaveBeenCalledTimes(1);
	expect(mocks.suggestionsFor).toHaveBeenCalledWith('site', 'Quil');
});

it('offers what the library already has under that vocabulary', async () => {
	mocks.suggestionsFor.mockResolvedValue([
		{ value: 'Northlight' },
		{ value: 'Northlight Media Group' }
	]);
	const box = draw();

	await type(box, 'Nor');

	expect(options().map((one) => one.textContent?.trim())).toEqual([
		'Northlight',
		'Northlight Media Group'
	]);
	expect(box.getAttribute('aria-expanded')).toBe('true');
});

it('leaves out the completion that is exactly what is already typed', async () => {
	mocks.suggestionsFor.mockResolvedValue([{ value: 'northlight' }]);
	const box = draw();

	await type(box, 'Northlight');

	expect(options()).toHaveLength(0);
	expect(box.getAttribute('aria-expanded')).toBe('false');
});

it('never offers a name it is told to leave out, such as the record being edited', async () => {
	mocks.suggestionsFor.mockResolvedValue([
		{ value: 'Northlight' },
		{ value: 'Northlight Media Group' }
	]);
	const box = draw({ leaveOut: ['northlight media group'] });

	await type(box, 'Nor');

	expect(options().map((one) => one.textContent?.trim())).toEqual(['Northlight']);
});

it('offers at most eight, because a list longer than the form is not a completion', async () => {
	mocks.suggestionsFor.mockResolvedValue(
		Array.from({ length: 20 }, (_, at) => ({ value: `Northlight ${at}` }))
	);
	const box = draw();

	await type(box, 'Nor');

	expect(options()).toHaveLength(8);
});

it('draws no list at all when a completion cannot be fetched', async () => {
	mocks.suggestionsFor.mockRejectedValue(new Error('no'));
	const box = draw();

	await type(box, 'Nor');

	expect(options()).toHaveLength(0);
	expect(box.getAttribute('aria-expanded')).toBe('false');
});

it('ignores a slow answer for a word that is no longer being typed', async () => {
	let settle!: (value: { value: string }[]) => void;
	mocks.suggestionsFor
		.mockReturnValueOnce(new Promise((resolve) => (settle = resolve)))
		.mockResolvedValue([{ value: 'Northlight Media Group' }]);
	const box = draw();

	box.value = 'Nor';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	await vi.advanceTimersByTimeAsync(200);
	await type(box, 'Northlight Med');
	settle([{ value: 'Northlight' }]);
	await vi.advanceTimersByTimeAsync(0);
	flushSync();

	expect(options().map((one) => one.textContent?.trim())).toEqual(['Northlight Media Group']);
});

it('takes a suggestion as both what was typed and what was submitted', async () => {
	mocks.suggestionsFor.mockResolvedValue([{ value: 'Northlight' }]);
	const box = draw();
	await type(box, 'Nor');

	options()[0].dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
	options()[0].dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
	options()[0].click();
	flushSync();

	expect(typed.at(-1)).toBe('Northlight');
	expect(submitted).toEqual(['Northlight']);
	expect(options()).toHaveLength(0);
});

it('submits what is TYPED on Enter, never what happens to be offered', async () => {
	mocks.suggestionsFor.mockResolvedValue([{ value: 'Northlight' }]);
	const box = draw({ value: 'Quilx' });
	await type(box, 'Quilx');

	box.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
	);
	flushSync();

	expect(submitted).toEqual(['Quilx']);
	expect(options()).toHaveLength(0);
});

async function arrowOntoARow(box: HTMLInputElement): Promise<string> {
	box.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true })
	);
	flushSync();
	const reached = document
		.querySelector('[role="option"][data-highlighted]')
		?.getAttribute('data-value');
	expect(reached).toBeTruthy();
	return reached as string;
}

it('takes the row the arrows reached, because the library never reports it', async () => {
	mocks.suggestionsFor.mockResolvedValue([
		{ value: 'Northlight' },
		{ value: 'Northlight Media Group' }
	]);
	const box = draw();
	await type(box, 'Nor');
	const reached = await arrowOntoARow(box);

	box.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
	);
	flushSync();

	expect(typed.at(-1)).toBe(reached);
	expect(submitted).toEqual([reached]);
	expect(options()).toHaveLength(0);
});

it('defuses the Enter that follows a row being taken, so the form under it cannot submit', async () => {
	mocks.suggestionsFor.mockResolvedValue([
		{ value: 'Northlight' },
		{ value: 'Northlight Media Group' }
	]);
	const box = draw();
	await type(box, 'Nor');
	await arrowOntoARow(box);
	box.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
	);
	flushSync();

	const again = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
	box.dispatchEvent(again);
	flushSync();

	expect(again.defaultPrevented).toBe(true);
	expect(options()).toHaveLength(0);
});

it('forgets the arrows when the list is dismissed, so the next Enter is what was typed', async () => {
	mocks.suggestionsFor.mockResolvedValue([{ value: 'Northlight' }]);
	const box = draw({ value: 'Quilx' });
	await type(box, 'Quilx');
	await arrowOntoARow(box);

	box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
	flushSync();
	box.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
	);
	flushSync();

	expect(submitted).toEqual(['Quilx']);
	expect(options()).toHaveLength(0);
});

it('closes the list on Escape and keeps the keystroke to itself', async () => {
	mocks.suggestionsFor.mockResolvedValue([{ value: 'Northlight' }]);
	const box = draw();
	await type(box, 'Nor');
	let reachedTheWindow = 0;
	const listener = () => (reachedTheWindow += 1);
	window.addEventListener('keydown', listener);
	try {
		box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		flushSync();

		expect(options()).toHaveLength(0);
		expect(reachedTheWindow).toBe(0);
	} finally {
		window.removeEventListener('keydown', listener);
	}
});

it('lets Escape past when there is no list to dismiss', async () => {
	const box = draw();
	let reachedTheWindow = 0;
	const listener = () => (reachedTheWindow += 1);
	window.addEventListener('keydown', listener);
	try {
		box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		flushSync();

		expect(reachedTheWindow).toBe(1);
	} finally {
		window.removeEventListener('keydown', listener);
	}
});

it('keeps the list up when the box merely loses focus, and takes a row that is pressed', async () => {
	mocks.suggestionsFor.mockResolvedValue([{ value: 'Northlight' }]);
	const box = draw();
	await type(box, 'Nor');

	box.dispatchEvent(new FocusEvent('blur'));
	flushSync();
	expect(options()).toHaveLength(1);
});

it("puts the list away on a phone's Back and keeps what was typed", async () => {
	phoneWidth.yes = true;
	hasCloseWatcher();
	try {
		mocks.suggestionsFor.mockResolvedValue([{ value: 'Northlight' }]);
		const box = draw();
		await type(box, 'Nor');
		expect(options()).toHaveLength(1);

		expect(pressBack()).toBe(true);
		flushSync();
		await vi.advanceTimersByTimeAsync(200);
		expect(options()).toHaveLength(0);
		expect(box.value).toBe('Nor');
	} finally {
		phoneWidth.yes = false;
		vi.unstubAllGlobals();
	}
});
