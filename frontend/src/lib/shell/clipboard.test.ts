import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { canReadClipboard, copyText, readClipboard } from './clipboard';

afterEach(() => {
	delete window.sift;
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

function pretendSecureBrowser(items: unknown[]) {
	vi.stubGlobal('isSecureContext', true);
	vi.stubGlobal('navigator', { clipboard: { read: vi.fn(async () => items) } });
}

describe('canReadClipboard', () => {
	it('is true in the desktop client, whatever the connection is', () => {
		vi.stubGlobal('isSecureContext', false);
		window.sift = { readClipboard: async () => ({ text: '', image: null }) };

		expect(canReadClipboard()).toBe(true);
	});

	it('is true over HTTPS in a browser', () => {
		pretendSecureBrowser([]);
		expect(canReadClipboard()).toBe(true);
	});

	it('is false over plain http in a browser', () => {
		vi.stubGlobal('isSecureContext', false);
		vi.stubGlobal('navigator', {});

		expect(canReadClipboard()).toBe(false);
	});
});

describe('readClipboard', () => {
	it('hands back a link the desktop client read from the operating system', async () => {
		window.sift = { readClipboard: async () => ({ text: 'https://example.com/a', image: null }) };

		expect(await readClipboard()).toEqual({ text: 'https://example.com/a', file: null });
	});

	it('names a pasted picture by when it was pasted', async () => {
		window.sift = {
			readClipboard: async () => ({ text: '', image: 'data:image/png;base64,AAAA' })
		};
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => ({
				blob: async () => new Blob([new Uint8Array([1])], { type: 'image/png' })
			}))
		);

		const { file } = await readClipboard();

		expect(file?.name).toMatch(/^Pasted \d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2}\.png$/);
		expect(file?.type).toBe('image/png');
	});

	it('answers nothing at all in a plain-http browser rather than throwing', async () => {
		vi.stubGlobal('isSecureContext', false);
		vi.stubGlobal('navigator', {});

		expect(await readClipboard()).toEqual({ text: '', file: null });
	});

	it('answers nothing when the browser refuses the read', async () => {
		vi.stubGlobal('isSecureContext', true);
		vi.stubGlobal('navigator', {
			clipboard: {
				read: vi.fn(async () => {
					throw new Error('NotAllowedError');
				})
			}
		});

		expect(await readClipboard()).toEqual({ text: '', file: null });
	});

	// quirk: jsdom has no Content-Security-Policy, so a fetch that a real page refuses succeeds in it
	it('turns a pasted picture into a file with no network request at all', async () => {
		const fetching = vi.fn(async () => {
			throw new TypeError('Failed to fetch');
		});
		vi.stubGlobal('fetch', fetching);
		const png =
			'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
		window.sift = { readClipboard: vi.fn(async () => ({ text: '', image: png })) };

		const { file } = await readClipboard();

		expect(file).not.toBeNull();
		expect(file?.type).toBe('image/png');
		expect(file?.size).toBeGreaterThan(0);
		expect(fetching).not.toHaveBeenCalled();
	});

	it('names a pasted picture for when it was taken, not with a counter', async () => {
		const png =
			'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
		window.sift = { readClipboard: vi.fn(async () => ({ text: '', image: png })) };

		const { file } = await readClipboard();

		expect(file?.name).toMatch(/^Pasted \d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2}\.png$/);
	});

	it('answers no picture for a data URL that is not base64, rather than a broken file', async () => {
		window.sift = {
			readClipboard: vi.fn(async () => ({ text: '', image: 'data:image/png,not-base64' }))
		};

		expect((await readClipboard()).file).toBeNull();
	});

	it('prefers a picture over text when the clipboard holds both', async () => {
		pretendSecureBrowser([
			{
				types: ['text/plain', 'image/png'],
				getType: async (type: string) =>
					type === 'image/png'
						? new Blob([new Uint8Array([1])], { type: 'image/png' })
						: new Blob(['https://example.com/a'], { type: 'text/plain' })
			}
		]);

		const { file, text } = await readClipboard();

		expect(file).not.toBeNull();
		expect(text).toBe('');
	});
});

// quirk: jsdom has no execCommand at all, and its select() does not move the focus
function pretendCopyWorks(): void {
	Object.defineProperty(document, 'execCommand', {
		configurable: true,
		writable: true,
		value: () => true
	});
	vi.spyOn(HTMLTextAreaElement.prototype, 'select').mockImplementation(function (
		this: HTMLTextAreaElement
	) {
		this.focus();
	});
}

describe('copying over a connection with no clipboard object at all', () => {
	it('gives the focus back to whatever had it', async () => {
		vi.stubGlobal('isSecureContext', false);
		vi.stubGlobal('navigator', {});
		pretendCopyWorks();
		const presser = document.createElement('button');
		document.body.append(presser);
		presser.focus();

		const landed = await copyText('a-picture.jpg');

		expect(landed).toBe(true);
		expect(document.activeElement).toBe(presser);
		presser.remove();
	});

	it('leaves the focus alone when what had it has gone from the page', async () => {
		vi.stubGlobal('isSecureContext', false);
		vi.stubGlobal('navigator', {});
		pretendCopyWorks();
		const gone = document.createElement('button');
		document.body.append(gone);
		gone.focus();
		gone.remove();

		expect(await copyText('a-picture.jpg')).toBe(true);
	});
});
