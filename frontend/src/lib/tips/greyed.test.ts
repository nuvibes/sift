import { expect, it } from 'vitest';

import { GREYED, momentary, needsSetting } from './greyed';

it('gives every reason as one sentence, and no two the same', () => {
	const said = Object.values(GREYED);
	for (const one of said) expect(one).toMatch(/^[A-Z][^.!?]*\.$/);
	expect(new Set(said).size).toBe(said.length);
});

it('hands a press in flight on unchanged', () => {
	expect(momentary(true)).toBe(true);
	expect(momentary(false)).toBe(false);
});

it('names the setting to turn on first', () => {
	expect(needsSetting('Resume where you left off')).toBe(
		'Turn on Resume where you left off first.'
	);
});
