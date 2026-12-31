import { expect, it } from 'vitest';

import { COPY } from './GraphicsCard.search';

it('says how much to download and how much room it needs while it installs', () => {
	expect(COPY.install.note('1.3 GB', COPY.install.room('3.1 GB'))).toBe(
		'1.3 GB to download. Needs 3.1 GB of free space during installation'
	);
});
