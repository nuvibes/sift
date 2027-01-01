import { describe, expect, it } from 'vitest';

import { movedAddress } from './moved';

describe('a renamed top-level address', () => {
	it('leads to the word that answers for it now', () => {
		expect(movedAddress('platforms')).toBe('sites');
	});

	it('is null where nothing moved, so a page that redirects does not invent a destination', () => {
		expect(movedAddress('sites')).toBeNull();
		expect(movedAddress('people')).toBeNull();
		expect(movedAddress('toString')).toBeNull();
	});
});
