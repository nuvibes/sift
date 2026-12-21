import { describe, expect, it } from 'vitest';

import source from './StageNotice.svelte?raw';
import button from '$lib/components/common/Button.svelte?raw';

describe('StageNotice', () => {
	/*
	 * On a phone every press on the viewer reaches 44, and so must the mark in the picture's corner.
	 * The mark is the shared Button's square at the one press height, which is the touch target on a
	 * phone, so it sets no size of its own: a size here would undo that.
	 */
	it('sizes the mark as every glyph press, the one height, a finger on a phone', () => {
		const rule = source.slice(source.indexOf('.notice :global(.mark) {'));
		expect(rule).not.toMatch(/^[^}]*(inline|block)-size:/);
		expect(source).toMatch(/<Button[^>]*class="mark"/);
		expect(source).not.toMatch(/<Button[^>]*size=/);
		expect(button).toContain('inline-size: var(--control-height);');
	});
});
