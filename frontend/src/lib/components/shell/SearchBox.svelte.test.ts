import { afterEach, describe, expect, it, vi } from 'vitest';
import searchSuggestionsSource from '$lib/components/shell/SearchSuggestions.svelte?raw';
import { flushSync, mount, tick, unmount } from 'svelte';
import { goto } from '$app/navigation';
import { pushState } from '$app/navigation';
import { availability } from '$lib/jobs/semantic-runs.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import SearchBox from './SearchBox.svelte';
import source from './SearchBox.svelte?raw';
import tabsSource from '$lib/components/common/Tabs.svelte?raw';
import { fromBar } from '$lib/shell/motion.svelte';
import { api } from '$lib/api/client';
import { FIELD_FLOOR, screenBar } from './screen-bar.svelte';
import { shiftInto } from './SearchSuggestions.svelte';
import { searchBox } from '$lib/search/search.svelte';

vi.mock('$lib/shell/motion.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/shell/motion.svelte')>();
	return { ...real, fromBar: vi.fn(real.fromBar) };
});

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) =>
			path === '/search/suggest'
				? { token: null, filters: [], matches: [], recent: [], replace_from: 0, for_query: '' }
				: { text: '', clauses: [], terms: {}, problems: [] }
		),
		del: vi.fn(async () => undefined),
		post: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));

const at = vi.hoisted(() => ({ url: new URL('http://localhost/browse') }));

const meaning = vi.hoisted(() => ({ available: false, why: 'off' }));

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	afterNavigate: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		get url() {
			return at.url;
		}
	}
}));
vi.mock('$lib/search/semantic.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/search/semantic.svelte')>()),
	semanticAvailable: async () => {
		if (meaning.why === 'refused') throw new Error('offline');
		return { available: meaning.available, why: meaning.available ? null : meaning.why };
	}
}));

let host: HTMLElement;
let box: Record<string, unknown> | null = null;

afterEach(async () => {
	if (box) void unmount(box);
	box = null;
	host?.remove();
	at.url = new URL('http://localhost/browse');
	meaning.available = false;
	meaning.why = 'off';
	session.viewer = undefined;
	await availability.refresh();
});

function render() {
	host = document.createElement('div');
	document.body.append(host);
	box = mount(SearchBox, { target: host });
	return host;
}

async function ready() {
	const box = render();
	flushSync();
	await Promise.resolve();
	flushSync();
	return box;
}

function field(): HTMLInputElement {
	return host.querySelector('input[type="search"]') as HTMLInputElement;
}

function pick(row: HTMLElement) {
	row.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
	flushSync();
}

function offering(box: HTMLElement, suggestions: Record<string, unknown>) {
	return import('$lib/search/search.svelte').then(({ searchBox }) => {
		searchBox.suggestions = {
			token: null,
			filters: [],
			matches: [],
			recent: [],
			replace_from: 0,
			for_query: '',
			...suggestions
		} as never;
		searchBox.open = true;
		flushSync();
		return box;
	});
}

const PEOPLE_FILTER = {
	field: 'people',
	label: 'Person',
	hint: 'who is in it',
	example: 'people:jane'
};

describe('choosing a filter from the dropdown', () => {
	it('says where a filter that takes an id is set, and shows no id', async () => {
		const box = render();
		const like = { field: 'like', label: 'Similar to this', hint: 'One file', example: 'like:' };
		await offering(box, { filters: [{ ...like, set_from: 'from a file' }], replace_from: 0 });

		const row = box.querySelector('[role="option"]') as HTMLElement;
		const details = [...row.querySelectorAll('.detail')].map((one) => one.textContent?.trim());
		expect(details).toEqual(['like:', 'from a file']);
	});

	it('draws it as a chip straight away, not as text in the box', async () => {
		const box = render();
		await offering(box, { filters: [PEOPLE_FILTER], replace_from: 0 });

		pick(box.querySelector('[role="option"]') as HTMLElement);

		expect(box.querySelector('.chip.pending')?.textContent).toContain('people:');
		expect(field().value).toBe('');
	});

	it('takes the half-typed word it was made from out of the box', async () => {
		const box = render();
		field().value = 'peo';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await offering(box, { filters: [PEOPLE_FILTER], replace_from: 0 });

		pick(box.querySelector('[role="option"]') as HTMLElement);

		expect(field().value).toBe('');
	});

	it('does not eat a word that was already there', async () => {
		const box = await ready();
		field().value = 'holiday peo';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await offering(box, {
			filters: [PEOPLE_FILTER],
			replace_from: 8,
			for_query: 'holiday peo'
		});

		pick(box.querySelector('[role="option"]') as HTMLElement);

		expect(box.querySelector('.chip.pending')?.textContent).toContain('people:');
		expect(box.querySelector('.leading')?.textContent).toBe('holiday');
		expect(field().value, 'the word was swallowed as the filter value').toBe('');
	});

	it('and hands the word back when the filter is abandoned', async () => {
		const box = await ready();
		field().value = 'holiday peo';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await offering(box, {
			filters: [PEOPLE_FILTER],
			replace_from: 8,
			for_query: 'holiday peo'
		});
		pick(box.querySelector('[role="option"]') as HTMLElement);

		(box.querySelector('[aria-label="Remove the people filter"]') as HTMLButtonElement).click();
		flushSync();

		expect(box.querySelector('.chip.pending')).toBeNull();
		expect(field().value).toBe('holiday ');
	});
});

describe('taking a filter back off with one press', () => {
	async function withPending() {
		const box = render();
		await offering(box, { filters: [PEOPLE_FILTER], replace_from: 0 });
		pick(box.querySelector('[role="option"]') as HTMLElement);
		return box;
	}

	function backspaceAtTheStart() {
		const input = field();
		input.setSelectionRange(0, 0);
		input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Backspace', bubbles: true }));
		flushSync();
	}

	it('removes the whole of a half-finished filter', async () => {
		const box = await withPending();
		expect(box.querySelector('.chip.pending')).not.toBeNull();

		backspaceAtTheStart();

		expect(box.querySelector('.chip.pending')).toBeNull();
	});

	it('has a button of its own for the pointer', async () => {
		const box = await withPending();

		(box.querySelector('[aria-label="Remove the people filter"]') as HTMLElement).click();
		flushSync();

		expect(box.querySelector('.chip.pending')).toBeNull();
	});

	it('leaves the text alone when the caret is not at the start', async () => {
		const box = await withPending();
		field().value = 'jane';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();

		const input = field();
		input.setSelectionRange(4, 4);
		input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Backspace', bubbles: true }));
		flushSync();

		expect(box.querySelector('.chip.pending')).not.toBeNull();
	});
});

describe('typing a filter out by hand', () => {
	async function typing(box: HTMLElement, text: string, answer: Record<string, unknown>) {
		field().value = text;
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await offering(box, { for_query: text, ...answer });
	}

	it('turns into the same chip that clicking the filter makes', async () => {
		const box = await ready();
		await typing(box, 'tags:', { token: 'tags', replace_from: 0 });

		expect(box.querySelector('.chip.pending')?.textContent).toContain('tags:');
		expect(field().value).toBe('');
	});

	it('does the same for a filter with nothing to suggest under it', async () => {
		const box = await ready();
		await typing(box, 'rating:', { token: 'rating', replace_from: 0 });

		expect(box.querySelector('.chip.pending')?.textContent).toContain('rating:');
		expect(field().value).toBe('');
	});

	it('leaves a filter that already has a value being typed as it is', async () => {
		const box = await ready();
		await typing(box, 'tags:bik', { token: 'tags', replace_from: 0 });

		expect(box.querySelector('.chip.pending')).toBeNull();
		expect(field().value).toBe('tags:bik');
	});

	it('keeps free text in front of the filter, and still makes the chip', async () => {
		const box = await ready();
		await typing(box, 'beach tags:', { token: 'tags', replace_from: 6 });

		expect(box.querySelector('.chip.pending')?.textContent).toContain('tags:');
		expect(field().value).toBe('');
		expect(box.querySelector('.leading')?.textContent).toBe('beach');
	});

	it('ignores an answer that describes a line which has since changed', async () => {
		const box = await ready();
		await typing(box, 'tags:', { token: 'tags', replace_from: 0, for_query: 'tag' });

		expect(box.querySelector('.chip.pending')).toBeNull();
	});
});

describe('backspacing into a finished chip', () => {
	async function withFinishedChip(value = 'bikini') {
		const box = await ready();
		await offering(box, { filters: [{ ...PEOPLE_FILTER, field: 'tags' }], replace_from: 0 });
		pick(box.querySelector('[role="option"]') as HTMLElement);
		await offering(box, {
			token: 'tags',
			matches: [{ value, detail: null, count: 1, field: 'tags' }],
			replace_from: 0,
			for_query: 'tags:'
		});
		pick(box.querySelector('[role="option"]') as HTMLElement);
		return box;
	}

	function backspaceAtTheStart() {
		const input = field();
		input.setSelectionRange(0, 0);
		input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Backspace', bubbles: true }));
		flushSync();
	}

	it('keeps the field and hands the value back as text', async () => {
		const box = await withFinishedChip();
		expect(box.querySelector('.chip:not(.pending)')).not.toBeNull();

		backspaceAtTheStart();
		await tick();

		expect(box.querySelector('.chip:not(.pending)')).toBeNull();
		expect(box.querySelector('.chip.pending')?.textContent).toContain('tags:');
		expect(field().value).toBe('bikini');
	});

	it('leaves the caret at the end of the value, so the next press eats it', async () => {
		const box = await withFinishedChip();

		backspaceAtTheStart();
		await tick();

		expect(field().selectionStart).toBe('bikini'.length);
		expect(box.querySelector('.chip.pending')).not.toBeNull();
	});

	it('writes a multi-word value back quoted, so the query still means the same thing', async () => {
		const box = await withFinishedChip('beach party');

		backspaceAtTheStart();
		await tick();

		expect(field().value).toBe('"beach party"');
		expect(box.querySelector('.chip.pending')?.textContent).toContain('tags:');
	});

	it('drops the field on the press after the value is gone', async () => {
		const box = await withFinishedChip();
		backspaceAtTheStart();
		await tick();
		expect(box.querySelector('.chip.pending')).not.toBeNull();

		field().value = '';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		backspaceAtTheStart();

		expect(box.querySelector('.chip.pending')).toBeNull();
		expect(box.querySelector('.chip')).toBeNull();
	});
});

describe('choosing a value for a filter already chosen', () => {
	it('turns the pair into one finished chip', async () => {
		const box = render();
		await offering(box, { filters: [PEOPLE_FILTER], replace_from: 0 });
		pick(box.querySelector('[role="option"]') as HTMLElement);

		await offering(box, {
			token: 'people',
			matches: [{ value: 'Jane Doe', detail: null, count: 2, field: 'people' }],
			replace_from: 0,
			for_query: 'people:'
		});
		pick(box.querySelector('[role="option"]') as HTMLElement);

		expect(box.querySelector('.chip.pending')).toBeNull();
		const chip = box.querySelector('.chip:not(.pending)');
		expect(chip?.textContent).toContain('people:');
		expect(chip?.textContent).toContain('Jane Doe');
	});
});

describe('the search-by-meaning control', () => {
	function control(): HTMLButtonElement | null {
		return host.querySelector('[role="tab"][aria-label="Smart Search"]');
	}

	function wordsControl(): HTMLButtonElement | null {
		return host.querySelector('[role="tab"][aria-label="Search"]');
	}

	async function box() {
		await availability.refresh();
		render();
		flushSync();
		await vi.waitFor(() => expect(control()).not.toBeNull());
	}

	function signedInAs(role: 'admin' | 'guest') {
		session.viewer = { id: 'u1', username: 'kate', role } as Viewer;
	}

	async function hintOnTheSparkle(): Promise<string> {
		const matches = control()!.matches.bind(control()!);
		control()!.matches = ((asked: string) =>
			asked === ':focus-visible' || matches(asked)) as typeof matches;
		control()!.focus();
		await vi.waitFor(() => expect(document.querySelector('[role="tooltip"]')).not.toBeNull());
		const tip = document.querySelector('[role="tooltip"]')!;
		const [heading, ...sentence] = [...tip.childNodes].map((one) => one.textContent!.trim());
		return [heading, ...sentence].filter(Boolean).join(': ');
	}

	function asked(): URL {
		return new URL(String(vi.mocked(goto).mock.calls.at(-1)?.[0]));
	}

	it('is lit up for use where the install can answer that way', async () => {
		meaning.available = true;
		await box();

		expect(control()?.getAttribute('aria-selected')).toBe('false');
		expect(control()?.querySelector('.greyed')).toBeNull();
	});

	it.each([
		[
			'off',
			'Turn on Smart Search in Settings first.',
			'Smart Search is off, and only admins can turn it on.',
			'semantic.enabled'
		],
		[
			'held_off',
			'Smart Search is off until you restart Sift.',
			'Smart Search is off until you restart Sift.',
			'semantic.status'
		],
		[
			'no_models',
			'Download the Smart Search models in Settings first.',
			"An admin hasn't downloaded the Smart Search models yet.",
			'semantic.download'
		],
		[
			'device',
			'Choose another device for Smart Search in Settings first.',
			"Smart Search can't run until an admin chooses another device.",
			'semantic.device'
		],
		[
			'gpu_stopped',
			'The GPU stopped responding, so Sift tries Smart Search again in a minute.',
			'The GPU stopped responding, so Sift tries Smart Search again in a minute.',
			'semantic.status'
		],
		[
			'runtime',
			"Smart Search couldn't start, so restart Sift to try again.",
			"Smart Search couldn't start, so restart Sift to try again.",
			'semantic.status'
		],
		[
			'unsupported',
			"The computer running Sift can't run Smart Search.",
			"The computer running Sift can't run Smart Search.",
			'semantic.status'
		],
		[
			'refused',
			"Sift couldn't check Smart Search, so reload the page.",
			"Sift couldn't check Smart Search, so reload the page.",
			null
		]
	])('is greyed and says why: %s', async (why, admin, guest, row) => {
		meaning.why = why;
		signedInAs('admin');
		await box();

		expect(control()!.querySelector('.greyed')).not.toBeNull();
		expect(wordsControl()!.getAttribute('aria-selected')).toBe('true');
		expect(await hintOnTheSparkle()).toBe(`Smart Search: ${admin}`);

		vi.mocked(goto).mockClear();
		vi.mocked(pushState).mockClear();
		control()!.click();
		flushSync();
		expect(goto).not.toHaveBeenCalled();
		if (row) {
			expect(control()!.getAttribute('aria-disabled')).toBeNull();
			expect(pushState).toHaveBeenCalledWith(`/settings/semantic#${row}`, {
				settings: 'semantic'
			});
		} else {
			expect(control()!.getAttribute('aria-disabled')).toBe('true');
			expect(pushState).not.toHaveBeenCalled();
		}

		signedInAs('guest');
		flushSync();
		(document.activeElement as HTMLElement).blur();
		await vi.waitFor(() => expect(document.querySelector('[role="tooltip"]')).toBeNull());
		expect(await hintOnTheSparkle()).toBe(`Smart Search: ${guest}`);
		vi.mocked(pushState).mockClear();
		control()!.click();
		expect(control()!.getAttribute('aria-disabled')).toBe('true');
		expect(pushState).not.toHaveBeenCalled();
		expect(goto).not.toHaveBeenCalled();
	});

	it('answers with the words where the address asks for Smart Search and it is greyed', async () => {
		at.url = new URL('http://localhost/search?q=dog&meaning=1');
		await box();

		expect(control()!.getAttribute('aria-selected')).toBe('false');
		expect(wordsControl()!.getAttribute('aria-selected')).toBe('true');
	});

	it('asks again when the box is next used, so a cleared reason does not stay on screen', async () => {
		meaning.why = 'gpu_stopped';
		await box();
		expect(control()!.querySelector('.greyed')).not.toBeNull();

		meaning.available = true;
		field().focus();

		await vi.waitFor(() => expect(control()!.querySelector('.greyed')).toBeNull());
	});

	it('draws the two ways of searching as one control', async () => {
		meaning.available = true;
		await box();

		const pair = host.querySelector('.modes [role="tablist"]') as HTMLElement;
		expect(pair.getAttribute('aria-label')).toBe('How to search');
		expect(pair.contains(control())).toBe(true);
		expect(pair.contains(wordsControl())).toBe(true);

		applyStyles(tabsSource, pair);
		try {
			expect(getComputedStyle(pair).getPropertyValue('block-size')).toBe(
				'calc(var(--control-height) - var(--space-1))'
			);
			expect(getComputedStyle(pair).background).toBe('var(--sift-surface-1)');
		} finally {
			removeStyles();
		}
	});

	it("sits the two on the box's own tone, the one answering still lifted", async () => {
		meaning.available = true;
		await box();

		const pair = host.querySelector('.modes [role="tablist"]') as HTMLElement;
		applyStyles(tabsSource, pair);
		applyStyles(source, host.querySelector('.modes'));
		try {
			expect(getComputedStyle(pair).background).toBe('rgba(0, 0, 0, 0)');
			const lift = pair.querySelector('.pill') as HTMLElement;
			expect(getComputedStyle(lift).background).toBe('var(--sift-surface-4)');
		} finally {
			removeStyles();
		}
	});

	it('lifts the answering one, and lights the sparkle with its wave', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search?q=dog&meaning=1');
		await box();

		const pair = host.querySelector('.modes [role="tablist"]') as HTMLElement;
		const segmented = pair.parentElement as HTMLElement;
		applyStyles(tabsSource, pair);
		try {
			const lift = pair.querySelector('.pill') as HTMLElement;
			expect(getComputedStyle(lift).background).toBe('var(--sift-surface-4)');
			expect(segmented.style.getPropertyValue('--at')).toBe('0');

			const glyph = control()!.querySelector('.tab > .icon') as HTMLElement;
			expect(getComputedStyle(glyph).backgroundImage).toBe('var(--sift-wave)');
			const plain = wordsControl()!.querySelector('.tab > .icon') as HTMLElement;
			expect(getComputedStyle(plain).backgroundImage).not.toBe('var(--sift-wave)');
		} finally {
			removeStyles();
		}
	});

	it('keeps the caret in the field when a mode is pressed', async () => {
		meaning.available = true;
		await box();

		const down = new MouseEvent('mousedown', { bubbles: true, cancelable: true });
		wordsControl()!.dispatchEvent(down);
		expect(down.defaultPrevented).toBe(true);
	});

	it('is one tab stop, the arrows moving along it', async () => {
		meaning.available = true;
		await box();

		expect(wordsControl()!.tabIndex).toBe(0);
		expect(control()!.tabIndex).toBe(-1);
		wordsControl()!.focus();
		wordsControl()!.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true })
		);
		expect(document.activeElement).toBe(control());
	});

	function pressInField(key: string, held: KeyboardEventInit = {}): KeyboardEvent {
		const field = host.querySelector('input[type="search"]') as HTMLInputElement;
		const event = new KeyboardEvent('keydown', {
			key,
			ctrlKey: true,
			bubbles: true,
			cancelable: true,
			...held
		});
		field.dispatchEvent(event);
		flushSync();
		return event;
	}

	it('moves to the sparkle from the field with Ctrl + Left', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search?q=dog');
		await box();
		vi.mocked(goto).mockClear();

		expect(pressInField('ArrowLeft').defaultPrevented).toBe(true);
		expect(asked().searchParams.get('meaning')).toBe('1');
	});

	it('and back to the glass with Ctrl + Right, leaving Ctrl + Shift to select words', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search?q=dog&meaning=1');
		await box();
		vi.mocked(goto).mockClear();

		const selecting = pressInField('ArrowLeft', { shiftKey: true });
		expect(selecting.defaultPrevented).toBe(false);
		expect(goto).not.toHaveBeenCalled();

		expect(pressInField('ArrowRight').defaultPrevented).toBe(true);
		expect(asked().searchParams.has('meaning')).toBe(false);
	});

	it('leaves Ctrl and the arrows to the field where Smart Search is greyed', async () => {
		await box();
		vi.mocked(goto).mockClear();

		expect(pressInField('ArrowLeft').defaultPrevented).toBe(false);
		expect(goto).not.toHaveBeenCalled();
	});

	it('reads as on when the address already asks for that order', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search?q=dog&sort=similarity');
		await box();

		expect(control()?.getAttribute('aria-selected')).toBe('true');
	});

	it('asks to search by meaning in its own parameter, from the first page of it', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search?q=dog&offset=120');
		await box();

		control()!.click();
		flushSync();

		expect(asked().searchParams.get('meaning')).toBe('1');
		expect(asked().searchParams.has('sort')).toBe(false);
		expect(asked().searchParams.has('offset')).toBe(false);
		expect(asked().searchParams.get('q')).toBe('dog');
	});

	it('takes the old spelling off the address, both switching on and switching off', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search?q=dog&sort=similarity');
		await box();

		wordsControl()!.click();
		flushSync();

		expect(asked().searchParams.has('sort')).toBe(false);
		expect(asked().searchParams.has('meaning')).toBe(false);
		expect(asked().searchParams.get('q')).toBe('dog');
	});

	it('keeps the query when the box has not seeded itself yet', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search?q=dog');
		await box();

		control()!.click();
		flushSync();

		expect(asked().searchParams.get('q')).toBe('dog');
	});

	it('asks for the model once on switching to it, and not again while typing', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search');
		await box();
		const prepares = () =>
			vi.mocked(api.post).mock.calls.filter(([path]) => path === '/semantic/prepare').length;
		vi.mocked(api.post).mockClear();
		vi.mocked(api.post).mockRejectedValueOnce(new Error('refused'));

		control()!.click();
		flushSync();
		await tick();
		for (const typed of ['d', 'do', 'dog']) {
			field().value = typed;
			field().dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
		}

		expect(prepares()).toBe(1);
	});

	it('asks nothing on switching back to the words', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search?q=dog&meaning=1');
		await box();
		vi.mocked(api.post).mockClear();

		wordsControl()!.click();
		flushSync();

		expect(asked().searchParams.has('meaning')).toBe(false);
		expect(api.post).not.toHaveBeenCalled();
	});

	it('takes the order back off when the words control is pressed', async () => {
		meaning.available = true;
		at.url = new URL('http://localhost/search?q=dog&sort=similarity');
		await box();

		wordsControl()!.click();
		flushSync();

		expect(asked().searchParams.has('sort')).toBe(false);
		expect(asked().searchParams.get('q')).toBe('dog');
	});
});

describe('a joining word between two values picked from the list', () => {
	function offer(box: HTMLElement, value: string, from: number, forQuery: string) {
		return offering(box, {
			token: 'tags',
			matches: [{ field: 'tags', value, detail: null, count: 1 }],
			replace_from: from,
			for_query: forQuery
		});
	}

	function rowFor(box: HTMLElement, value: string): HTMLElement {
		const rows = [...box.querySelectorAll('[role="option"]')] as HTMLElement[];
		const found = rows.find((row) => row.textContent?.includes(value));
		if (!found) throw new Error(`no row offering ${value}; saw ${rows.map((r) => r.textContent)}`);
		return found;
	}

	it('joins the two rather than leaving the word behind them', async () => {
		const box = await ready();

		field().value = 'bea';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await offer(box, 'beach', 0, 'bea');
		pick(rowFor(box, 'beach'));

		field().value = 'OR sun';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await offer(box, 'sunset', 14, 'tags:beach OR sun');
		pick(rowFor(box, 'sunset'));

		(box.querySelector('form') as HTMLFormElement).dispatchEvent(
			new Event('submit', { bubbles: true, cancelable: true })
		);
		flushSync();

		const url = new URL(String(vi.mocked(goto).mock.calls.at(-1)?.[0]));
		expect(url.searchParams.get('q')).toBe('tags:beach OR tags:sunset');
	});

	it('carries the filters of Browse when Enter is pressed on Browse', async () => {
		at.url = new URL('http://localhost/browse?tags=beach&sort=newest&offset=120');
		const onBrowse = await ready();
		field().value = 'dog';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		(onBrowse.querySelector('form') as HTMLFormElement).dispatchEvent(
			new Event('submit', { bubbles: true, cancelable: true })
		);
		flushSync();
		const fromBrowse = new URL(String(vi.mocked(goto).mock.calls.at(-1)?.[0]));
		expect([...fromBrowse.searchParams]).toEqual([
			['tags', 'beach'],
			['sort', 'newest'],
			['q', 'dog']
		]);
	});

	it('carries nothing of a wall when Enter is pressed there', async () => {
		at.url = new URL('http://localhost/people?sort=edited&from=01ABC&near=01DEF');
		const onWall = await ready();
		field().value = 'dog';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		(onWall.querySelector('form') as HTMLFormElement).dispatchEvent(
			new Event('submit', { bubbles: true, cancelable: true })
		);
		flushSync();
		const fromWall = new URL(String(vi.mocked(goto).mock.calls.at(-1)?.[0]));
		expect(fromWall.pathname).toBe('/browse');
		expect([...fromWall.searchParams]).toEqual([['q', 'dog']]);
	});

	it('is not what a matching entity does when nothing is half-typed', async () => {
		const box = await ready();

		field().value = 'bea';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await offering(box, {
			matches: [{ field: 'tags', value: 'beach', detail: null, count: 1, id: 'tag-1' }],
			replace_from: 0,
			for_query: 'bea'
		});

		expect((box.querySelector('[role="option"]') as HTMLElement).textContent).toContain('bea');

		pick(rowFor(box, 'beach'));

		expect(String(vi.mocked(goto).mock.calls.at(-1)?.[0])).toContain('tags=beach');
		expect(box.querySelector('.chip')).toBeNull();
	});

	it('still puts a value with nothing in front of it at the front', async () => {
		const box = await ready();

		field().value = 'bea';
		field().dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await offer(box, 'beach', 0, 'bea');
		pick(rowFor(box, 'beach'));

		expect(box.querySelector('.chip')?.textContent).toContain('beach');
		expect(field().value).toBe('');
	});
});

describe('a press lands on the row that was drawn', () => {
	it('even when a newer answer has already reached the store', async () => {
		const box = await ready();
		vi.mocked(goto).mockClear();

		await offering(box, { filters: [PEOPLE_FILTER], replace_from: 0 });
		const drawn = box.querySelector('[role="option"]') as HTMLElement;
		expect(drawn.textContent, 'the filter row is not the one on screen').toContain('people');

		const { searchBox } = await import('$lib/search/search.svelte');
		searchBox.suggestions = {
			token: null,
			filters: [],
			matches: [{ field: 'tags', value: 'beach', detail: null, count: 1 }],
			recent: [],
			replace_from: 0,
			for_query: ''
		} as never;

		pick(drawn);

		expect(box.querySelector('.chip')?.textContent ?? '').toContain('people:');
		expect(vi.mocked(goto)).not.toHaveBeenCalled();
	});
});

describe('putting the list away', () => {
	const up = () => field().getAttribute('aria-expanded') === 'true';

	async function listUp(): Promise<HTMLElement> {
		const box = await ready();
		await offering(box, { filters: [PEOPLE_FILTER], replace_from: 0 });
		expect(up(), 'the list never came up').toBe(true);
		return box;
	}

	function outside(): HTMLElement {
		const door = document.createElement('button');
		document.body.append(door);
		return door;
	}

	it('keeps it up through the click of the tap that opened it', async () => {
		await listUp();
		const door = outside();

		door.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }));
		flushSync();

		expect(up()).toBe(true);
		door.remove();
	});

	it('puts it away on a press outside, on the way down', async () => {
		await listUp();
		const door = outside();

		door.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }));
		flushSync();

		expect(up()).toBe(false);
		door.remove();
	});

	it('puts it away when the keyboard presses something outside', async () => {
		await listUp();
		const door = outside();

		door.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 0 }));
		flushSync();

		expect(up()).toBe(false);
		door.remove();
	});

	it('puts it away when Tab moves focus to something outside', async () => {
		await listUp();
		const door = outside();

		field().dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: door }));
		flushSync();

		expect(up()).toBe(false);
		door.remove();
	});

	it('keeps it up while focus moves inside the box, or goes nowhere', async () => {
		await listUp();

		field().dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: field() }));
		field().dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: null }));
		flushSync();

		expect(up()).toBe(true);
	});

	it('keeps it up for a press inside the box', async () => {
		await listUp();

		field().dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }));
		flushSync();

		expect(up()).toBe(true);
	});
});

describe('the list coming out from under the bar', () => {
	it('opens by the bar motion', async () => {
		vi.mocked(fromBar).mockClear();
		const box = await ready();
		await offering(box, { filters: [PEOPLE_FILTER], replace_from: 0 });
		await vi.waitFor(() => expect(box.querySelector('.popover')).not.toBeNull());
		expect(searchSuggestionsSource).toMatch(/class="popover" transition:fromBar/);
	});
});

describe('a wall with a search box of its own', () => {
	function askedToParse(): string[] {
		return vi
			.mocked(api.get)
			.mock.calls.filter(([path]) => path === '/search/parse')
			.map(([, options]) => String((options as { query: { q: string } }).query.q));
	}

	it('reads nothing from the address while the wall draws its own box', async () => {
		vi.mocked(api.get).mockClear();
		at.url = new URL('http://localhost/people?q=nat');
		const release = screenBar.claimOwnBox(Symbol('a wall box'));
		try {
			await ready();
			expect(field().value).toBe('');
			expect(askedToParse()).not.toContain('nat');
		} finally {
			release();
		}
	});

	it('keeps what was typed into it when the wall box writes its words', async () => {
		const release = screenBar.claimOwnBox(Symbol('a wall box'));
		try {
			await ready();
			field().value = 'beach';
			field().dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
			at.url = new URL('http://localhost/people?q=nat');
			release();
			const again = screenBar.claimOwnBox(Symbol('the same wall box'));
			flushSync();
			await Promise.resolve();
			flushSync();
			expect(field().value).toBe('beach');
			again();
		} finally {
			release();
		}
	});

	it('follows the address on a screen with no box of its own', async () => {
		vi.mocked(api.get).mockClear();
		at.url = new URL('http://localhost/browse?q=nat');
		await ready();
		expect(askedToParse()).toContain('nat');
	});
});

describe('the glyph at the head of every row', () => {
	it('names its kind to a screen reader and on hover', async () => {
		const box = await ready();
		await offering(box, {
			matches: [{ value: 'Ada Lumen', field: 'people', count: 3 }],
			recent: [{ kind: 'query', subject: 'beach', label: 'beach' }]
		});
		const glyphs = [...box.querySelectorAll('[role="option"] [role="img"]')].map((one) =>
			one.getAttribute('aria-label')
		);
		expect(glyphs).toEqual(['Person', 'Recent search']);
		const glyph = box.querySelector('[role="option"] [role="img"]') as HTMLElement;
		glyph.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe('Person');
		});
	});
});

describe('a recent search', () => {
	it('can be taken off the list on its own, leaving the others', async () => {
		const box = await ready();
		await offering(box, {
			recent: [
				{ kind: 'query', subject: 'beach', label: 'beach' },
				{ kind: 'query', subject: 'harbour', label: 'harbour' }
			]
		});
		const press = box.querySelector(
			'[aria-label="Remove beach from recent searches"]'
		) as HTMLElement;
		expect(press, 'no Remove on the row').not.toBeNull();
		pick(press);
		await Promise.resolve();
		flushSync();

		expect(vi.mocked(api.del)).toHaveBeenLastCalledWith('/search/history', {
			query: { q: 'beach' }
		});
		const left = [...box.querySelectorAll('[role="option"]')].map((one) => one.textContent);
		expect(left.some((words) => words?.includes('beach'))).toBe(false);
		expect(left.some((words) => words?.includes('harbour'))).toBe(true);
	});
});

describe("the Recent heading's Clear", () => {
	it('is a quiet press, not a link in a sentence', async () => {
		const box = await ready();
		await offering(box, { recent: [{ kind: 'query', subject: 'beach', label: 'beach' }] });
		const clear = [...box.querySelectorAll<HTMLButtonElement>('.head button')].find(
			(one) => one.textContent?.trim() === 'Clear'
		);

		expect(clear, 'no Clear beside Recent').toBeDefined();
		expect(clear!.classList.contains('quiet')).toBe(true);
		expect(clear!.classList.contains('link')).toBe(false);
	});
});

describe('the keyboard hint', () => {
	it('is no control of its own', async () => {
		await ready();
		const hint = host.querySelector('.search .shortcut') as HTMLElement;
		expect(hint, 'no hint drawn').not.toBeNull();
		expect(hint.tagName).not.toBe('BUTTON');
		expect(hint.getAttribute('aria-hidden')).toBe('true');
		expect(hint.hasAttribute('tabindex')).toBe(false);
	});

	it('puts the field to work with its list up when pressed, as the box itself does', async () => {
		await ready();
		const hint = host.querySelector('.search .shortcut') as HTMLElement;
		// quirk: A browser runs queued work between one listener and the next, and jsdom does not
		const redraw = () => flushSync();
		document.addEventListener('pointerdown', redraw);
		const down = new PointerEvent('pointerdown', { bubbles: true, cancelable: true, button: 0 });
		hint.dispatchEvent(down);
		document.removeEventListener('pointerdown', redraw);
		flushSync();

		expect(down.defaultPrevented, 'the press would blur the field it focuses').toBe(true);
		expect(document.activeElement).toBe(field());
		expect(host.querySelector('.search .shortcut'), 'the hint stayed over a box in use').toBeNull();
		expect(searchBox.open, 'the press put the list away again on its way past').toBe(true);
	});
});

describe('the list as wide as its rows', () => {
	it('is sized by its rows under the bar', async () => {
		const box = await ready();
		await offering(box, { filters: [PEOPLE_FILTER], replace_from: 0 });
		await vi.waitFor(() => expect(box.querySelector('.popover.wide')).not.toBeNull());
	});

	it('moves back inside the window by what it would overhang, never past the start', () => {
		expect(shiftInto(448, 600, 224, 1008)).toBe(-40);
		expect(shiftInto(448, 200, 224, 1008)).toBe(0);
		expect(shiftInto(100, 2000, 224, 1008)).toBe(124);
		expect(shiftInto(200, 200, 224, 1008)).toBe(24);
	});

	it('keeps the key hint out until it fits beside the typing room the floor leaves', () => {
		const shown = Number(/@container search-field \(max-width: (\d+)px\)/.exec(source)?.[1]);
		expect(shown).toBeGreaterThanOrEqual(FIELD_FLOOR - 18 + 59);
	});
});
