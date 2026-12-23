/* A browser whose decoder will not answer is asked by drawing instead. */
import { afterEach, expect, it, vi } from 'vitest';
import { drawsHeic, drawsHeicNow, forgetHeic } from './heic';

afterEach(() => {
	vi.unstubAllGlobals();
	forgetHeic();
});

it('takes the drawn sample for the answer, and keeps it', async () => {
	const ask = vi.fn().mockRejectedValue(new Error('no'));
	vi.stubGlobal('ImageDecoder', { isTypeSupported: ask });
	vi.stubGlobal(
		'Image',
		class {
			naturalWidth = 8;
			onload: (() => void) | null = null;
			set src(_sample: string) {
				queueMicrotask(() => this.onload?.());
			}
		}
	);
	expect(drawsHeicNow()).toBeUndefined();

	expect(await drawsHeic()).toBe(true);
	expect(await drawsHeic()).toBe(true);

	expect(ask).toHaveBeenCalledOnce();
	expect(drawsHeicNow()).toBe(true);
});
