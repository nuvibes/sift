import { pressWithMouse } from '../../../test-setup';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import AddButton from './AddButton.svelte';
import { FOLDERS_UNREAD } from '$lib/library/destinations.svelte';
import addSource from './AddButton.svelte?raw';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import { capture } from '$lib/capture/capture.svelte';
import { api } from '$lib/api/client';
import { swapMode } from '$lib/swap/mode.svelte';
import topBarSource from './TopBar.svelte?raw';
import { screenBar } from './screen-bar.svelte';

const clipboard = vi.hoisted(() => ({ readable: false }));
vi.mock('$lib/shell/clipboard', () => ({ canReadClipboard: () => clipboard.readable }));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => ({ folders: [] })),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => undefined)
	},
	request: vi.fn(async () => ({})),
	ApiError: class extends Error {}
}));

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

let host: HTMLElement;

beforeEach(() => {
	vi.restoreAllMocks();
});

afterEach(() => {
	host?.remove();
	for (const stale of document.querySelectorAll('.popover-panel')) stale.remove();
});

function trigger(): HTMLElement {
	return host.querySelector('button') as HTMLElement;
}

function render() {
	host = document.createElement('div');
	document.body.append(host);
	mount(AddButton, { target: host });
	flushSync();
	trigger().dispatchEvent(new MouseEvent('pointerenter', { bubbles: false }));
	flushSync();
	return host;
}

function panel(): HTMLElement | null {
	return document.querySelector('.popover-panel');
}

describe('the panel while it is being used', () => {
	it('is not taken away by the pointer leaving the button', async () => {
		render();
		const surface = panel();
		expect(surface, 'the panel never opened').not.toBeNull();

		surface?.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true }));
		trigger().dispatchEvent(new MouseEvent('pointerleave', { bubbles: false }));
		await new Promise((resolve) => setTimeout(resolve, 200));
		flushSync();

		expect(panel(), 'the panel closed under whatever was being used').not.toBeNull();
	});

	it('goes away again when it was only hovered', async () => {
		render();

		trigger().dispatchEvent(new MouseEvent('pointerleave', { bubbles: false }));

		await vi.waitFor(() => {
			flushSync();
			expect(panel()).toBeNull();
		});
	});
});

describe('choosing files', () => {
	it('sends what was picked, and shuts', () => {
		render();
		const submit = vi.spyOn(capture, 'submitFile').mockResolvedValue(undefined);
		const input = panel()?.querySelector('input[type="file"]') as HTMLInputElement;
		const file = new File(['x'], 'holiday.mp4', { type: 'video/mp4' });
		Object.defineProperty(input, 'files', { value: [file], configurable: true });

		input.dispatchEvent(new Event('change', { bubbles: true }));
		flushSync();

		expect(submit).toHaveBeenCalledWith(file, null);
	});
});

describe('pasting a link', () => {
	function paste(text: string) {
		const url = panel()?.querySelector('input[type="url"]') as HTMLInputElement;
		const event = new Event('paste', { bubbles: true, cancelable: true });
		Object.defineProperty(event, 'clipboardData', { value: { getData: () => text } });
		url.dispatchEvent(event);
		flushSync();
		return event;
	}

	it('starts fetching without waiting for the button', () => {
		const submit = vi.spyOn(capture, 'submitUrl').mockResolvedValue(undefined);
		render();

		paste('https://example.com/a-clip');

		expect(submit).toHaveBeenCalledWith('https://example.com/a-clip', null);
	});

	it('takes the paste over, so the text is not left behind to be sent twice', () => {
		vi.spyOn(capture, 'submitUrl').mockResolvedValue(undefined);
		render();

		const event = paste('https://example.com/a-clip');

		expect(event.defaultPrevented).toBe(true);
	});

	it('leaves anything that is not a whole web address alone', () => {
		const submit = vi.spyOn(capture, 'submitUrl').mockResolvedValue(undefined);
		render();

		paste('example.com/a-clip');
		paste('just some words');
		paste('file:///etc/passwd');
		paste('javascript:void 0');

		expect(submit).not.toHaveBeenCalled();
	});
});

describe('the folder chooser', () => {
	it('says which folder the default is', async () => {
		vi.mocked(api.get).mockImplementationOnce(async () => ({
			folders: [{ id: 'f1', name: 'Sift Downloads', rel_path: 'Sift Downloads' }]
		}));
		vi.mocked(api.get).mockImplementationOnce(async () => ({
			default: { scope: '*default*', naming: null, dest_folder_id: 'f1', downloader: null },
			sites: [],
			tokens: {},
			downloaders: []
		}));

		render();

		await vi.waitFor(() => {
			flushSync();
			expect(panel()?.querySelector('.ui-select-value')?.textContent).toContain(
				'Sift Downloads (default)'
			);
		});
	});

	it('makes a picked folder the default, so the downloads after it send none', async () => {
		const row = { scope: '*default*', naming: '{site}', dest_folder_id: 'f1', downloader: null };
		vi.mocked(api.get).mockImplementation(async (path: string) =>
			path === '/site-options'
				? { default: row, sites: [], tokens: {}, downloaders: [] }
				: {
						folders: [
							{ id: 'f1', name: 'Sift Downloads', rel_path: 'Sift Downloads' },
							{ id: 'f2', name: 'Clips', rel_path: 'Clips' }
						]
					}
		);
		const submit = vi.spyOn(capture, 'submitUrl').mockResolvedValue();
		render();
		await vi.waitFor(() => {
			flushSync();
			expect(panel()?.querySelector('.ui-select-value')?.textContent).toContain('(default)');
		});

		const press = (one: HTMLElement) => {
			pressWithMouse(one);
			flushSync();
		};
		press(panel()!.querySelector<HTMLElement>('.ui-select')!);
		const clips = await vi.waitFor(() => {
			const found = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find(
				(one) => one.textContent?.trim() === 'Clips'
			);
			expect(found).toBeTruthy();
			return found!;
		});
		press(clips);

		await vi.waitFor(() =>
			expect(api.put).toHaveBeenCalledWith('/site-options/' + '*default*', {
				body: { naming: '{site}', dest_folder_id: 'f2', downloader: null }
			})
		);
		const box = panel()!.querySelector<HTMLInputElement>('input[type="url"]')!;
		box.value = 'https://example.com/a-clip';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		box.form!.requestSubmit();
		expect(submit).toHaveBeenCalledWith('https://example.com/a-clip', null);
	});

	it('says nothing it cannot know when the default has never been set', async () => {
		vi.mocked(api.get).mockImplementationOnce(async () => ({
			folders: [{ id: 'f1', name: 'Clips', rel_path: 'Clips' }]
		}));
		vi.mocked(api.get).mockImplementationOnce(async () => ({
			default: { scope: '*default*', naming: null, dest_folder_id: null, downloader: null },
			sites: [],
			tokens: {},
			downloaders: []
		}));

		render();

		await vi.waitFor(() => {
			flushSync();
			expect(panel()?.querySelector('.ui-select-value')?.textContent).toContain(
				'Not set. Choose a folder for each download.'
			);
		});
	});
});

describe("the panel's words and its last row", () => {
	afterEach(() => swapMode.leave());

	it('names the folder row Download folder', async () => {
		vi.mocked(api.get).mockImplementationOnce(async () => ({
			folders: [{ id: 'f1', name: 'Clips', rel_path: 'Clips' }]
		}));
		render();
		await vi.waitFor(() => {
			flushSync();
			expect(panel()?.textContent).toContain('Download folder');
		});
		expect(panel()?.textContent).not.toContain('Where it goes');
	});

	it("says the paste box's sentence once the list holds no folder Sift may write to", async () => {
		let answer: (body: unknown) => void = () => {};
		vi.mocked(api.get).mockImplementationOnce(() => new Promise((done) => (answer = done)));
		render();
		expect(panel()?.textContent).not.toContain('You need a library folder');
		answer({ folders: [{ id: 'f1', name: 'Clips', rel_path: 'Clips', writable: false }] });
		await vi.waitFor(() => {
			flushSync();
			expect(panel()?.textContent).toContain(
				'You need a library folder before you can download. Add one first.'
			);
		});
		expect(panel()?.textContent).not.toContain('Download folder');
	});

	it('says the folders could not be read, never that there is none', async () => {
		let defaultAsked = false;
		vi.mocked(api.get).mockImplementationOnce(async () => {
			throw new Error('unreachable');
		});
		vi.mocked(api.get).mockImplementationOnce(async () => {
			defaultAsked = true;
			return { default: { dest_folder_id: null }, sites: [] };
		});
		render();
		await vi.waitFor(() => expect(defaultAsked).toBe(true));
		await new Promise((resolve) => setTimeout(resolve, 0));
		flushSync();
		expect(panel()?.textContent).not.toContain('You need a library folder');
		expect(panel()?.textContent).not.toContain('Download folder');
		expect(panel()?.textContent).toContain(FOLDERS_UNREAD);
	});

	it('puts swap mode at the bottom right, after Choose files, and closes to show the drawer', async () => {
		render();
		const last = panel()?.querySelector('.last-row');
		expect(last, 'there is no last row').not.toBeNull();
		expect(last?.parentElement?.lastElementChild, 'the row is not the last thing').toBe(last);
		const buttons = [...(last?.querySelectorAll('button') ?? [])];
		expect(buttons.at(-1)?.getAttribute('aria-label')).toBe('Choose what to offer in a Swap');
		expect(last?.textContent).toContain('Choose files');
		expect(addSource).toMatch(/\.last-row \{[^}]*justify-content: space-between;/);

		buttons.at(-1)?.click();
		await vi.waitFor(() => {
			flushSync();
			expect(swapMode.on).toBe(true);
			expect(panel(), 'the panel stayed over the drawer').toBeNull();
		});
	});

	it('is no longer on the top bar', () => {
		expect(topBarSource).not.toContain('SwapModeButton');
	});
});

describe('the paste half', () => {
	afterEach(() => {
		clipboard.readable = false;
	});

	it('stays on Add at every width, and the panel draws no second press', () => {
		clipboard.readable = true;
		const pasted = vi.spyOn(capture, 'pasteFromClipboard').mockResolvedValue(undefined);
		render();
		const half = host.querySelector<HTMLButtonElement>('.half.trail button');
		expect(half, 'no paste half beside Add').not.toBeNull();
		expect(panel()?.querySelector('[aria-label="Paste from clipboard"]')).toBeNull();
		half?.click();
		expect(pasted).toHaveBeenCalledWith(null);
	});
});

describe('Add on a bar short of room', () => {
	afterEach(() => {
		removeStyles();
		screenBar.compact = false;
		clipboard.readable = false;
	});

	it('draws its worded half as its glyph, keeps its name and the paste half', () => {
		clipboard.readable = true;
		screenBar.compact = true;
		render();
		const add = host.querySelector('.add') as HTMLElement;
		expect(add.classList.contains('compact')).toBe(true);
		applyStyles(addSource, add);
		const worded = trigger();
		expect(getComputedStyle(worded).inlineSize).toBe('var(--control-height)');
		expect(getComputedStyle(worded.querySelector('.label') as HTMLElement).display).toBe('none');
		expect(worded.getAttribute('aria-label'), 'Add lost its name with its word').toBe('Add');
		expect(host.querySelector('.half.trail button'), 'the paste half left Add').not.toBeNull();
	});
});

describe("Add at a phone's width", () => {
	afterEach(removeStyles);

	it('is a square whose word is its name, not a pill', () => {
		render();
		const button = trigger();
		const phone =
			'@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)';
		expect(addSource, 'Add has no phone rule').toContain(phone);
		applyStyles(addSource.replace(phone, '@media screen'), host.querySelector('.add'));

		const label = button.querySelector('.label') as HTMLElement;
		expect(label.textContent?.trim()).toBe('Add');
		expect(getComputedStyle(label).position).toBe('absolute');
		expect(getComputedStyle(label).clipPath).toBe('inset(50%)');
	});
});
