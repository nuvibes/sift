/* Somebody using Sift on any device: its own cause, said in one wording wherever eco mode is. */

import { describe, expect, it } from 'vitest';
import { ecoWhy, leafDimmed, turboModeSays, usingShare } from './turbo-mode';

describe('somebody using Sift', () => {
	it('is said on the leaf, the bolt, a phone and Activity, here and in client mode', () => {
		expect(ecoWhy('using')).toBe("someone's using Sift");
		expect(usingShare(25, 'using')).toBe(
			"In eco mode while someone's using Sift: using a quarter of this device"
		);
		expect(usingShare(50, 'using', [], true)).toBe(
			"In eco mode while someone's using Sift: using half of the device running Sift"
		);
		expect(turboModeSays('full', 25, 'using', [], false)).toBe(
			"Turbo mode on this device although someone's using Sift"
		);
	});

	it('is a person, so the leaf is not dimmed as it is for other programs', () => {
		expect(leafDimmed('less', 'using')).toBe(false);
	});
});
