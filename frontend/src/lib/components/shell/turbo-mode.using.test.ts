/* Somebody using Sift on any device: its own cause, said in one wording wherever eco mode is. */

import { describe, expect, it } from 'vitest';
import { imports } from '$lib/library/imports.svelte';
import { ecoWhy, leafDimmed, turboModeSays, usingShare } from './turbo-mode';

describe('somebody using Sift', () => {
	it('is said on the leaf, the bolt, a phone and Activity, here and in client mode', () => {
		expect(ecoWhy('using')).toBe('someone is using Sift');
		expect(usingShare(25, 'using')).toBe(
			"Sift's tasks are using a quarter of this device while someone is using Sift"
		);
		expect(usingShare(50, 'using', [], true)).toBe(
			"Sift's tasks are using half of the device running Sift while someone is using Sift"
		);
		imports.queue = { running: 2005 } as typeof imports.queue;
		expect(turboModeSays('full', 25, 'using', [], false)).toBe(
			'Sift is running 2,005 tasks and may use all of this device, even though someone is using Sift'
		);
	});

	it('is a person, so the leaf is not dimmed as it is for other programs', () => {
		expect(leafDimmed('less', 'using')).toBe(false);
	});
});
