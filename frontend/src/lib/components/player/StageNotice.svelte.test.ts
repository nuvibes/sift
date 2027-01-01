import { describe, expect, it } from 'vitest';

import source from './StageNotice.svelte?raw';
import button from '$lib/components/common/Button.svelte?raw';

describe('StageNotice', () => {
	it('sizes the mark as every glyph press, the one height, a finger on a phone', () => {
		const rule = source.slice(source.indexOf('.notice :global(.mark) {'));
		expect(rule).not.toMatch(/^[^}]*(inline|block)-size:/);
		expect(source).toMatch(/<Button[^>]*class="mark"/);
		expect(source).not.toMatch(/<Button[^>]*size=/);
		expect(button).toContain('inline-size: var(--control-height);');
	});
});
