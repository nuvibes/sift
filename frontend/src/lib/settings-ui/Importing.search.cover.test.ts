import { expect, it } from 'vitest';

import { COPY } from './Importing.search';

it("names the folders a scan can't read", () => {
	const said = (...names: string[]) =>
		COPY.scan.outOfReach(names.map((text) => ({ text }))).map((one) => one.text);
	expect(said('Holidays').join('')).toBe("Sift can't connect to Holidays.");
	expect(said('Holidays', 'Archive').join('')).toBe("Sift can't connect to Holidays and Archive.");
});
