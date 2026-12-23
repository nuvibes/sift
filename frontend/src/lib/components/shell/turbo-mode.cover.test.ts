import { expect, it } from 'vitest';

import { turboModeHeading } from './turbo-mode';

it('heads each state with the name of the mode Sift is in', () => {
	expect(turboModeHeading('less')).toBe('Eco mode');
	expect(turboModeHeading('full')).toBe('Turbo mode');
});
