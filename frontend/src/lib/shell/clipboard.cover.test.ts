/* Text copied and pasted through a browser that allows it, and a picture that does not decode. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { copyPicture, copyText, readClipboard } from './clipboard';

afterEach(() => {
	delete window.sift;
	vi.unstubAllGlobals();
});

function browser(clipboard: object) {
	vi.stubGlobal('isSecureContext', true);
	vi.stubGlobal('ClipboardItem', class {});
	vi.stubGlobal('navigator', { clipboard });
}

it('hands copied text to the browser, and leaves nothing on the page', async () => {
	const writeText = vi.fn(async () => undefined);
	browser({ writeText });

	expect(await copyText('tags:beach')).toBe(true);

	expect(writeText.mock.calls).toEqual([['tags:beach']]);
	expect(document.querySelector('textarea')).toBeNull();
});

it('says a picture that does not decode was not copied, and writes nothing', async () => {
	const write = vi.fn(async () => undefined);
	browser({ write });
	vi.stubGlobal('createImageBitmap', vi.fn().mockRejectedValue(new Error('no')));

	expect(await copyPicture(new Blob(['x'], { type: 'image/webp' }))).toBe(false);

	expect(write).not.toHaveBeenCalled();
});

describe('pasting', () => {
	it('takes text out of the browser without the space around it', async () => {
		const plain = {
			types: ['text/html', 'text/plain'],
			getType: async (type: string) => ({
				text: async () => (type === 'text/plain' ? ' https://example.com/a \n' : '<b>no</b>')
			})
		};
		browser({ read: async () => [plain] });

		expect(await readClipboard()).toEqual({ text: 'https://example.com/a', file: null });
	});

	it('keeps the text where the picture beside it is damaged', async () => {
		window.sift = {
			readClipboard: async () => ({ text: 'dusk', image: 'data:image/png;base64,%%%' })
		};

		expect(await readClipboard()).toEqual({ text: 'dusk', file: null });
	});
});
