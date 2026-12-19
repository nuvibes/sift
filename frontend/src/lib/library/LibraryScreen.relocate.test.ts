/* Change location from one library folder's menu acts on that folder alone. */
import { expect, it } from 'vitest';

import source from './LibraryScreen.svelte?raw';

it('opens Change location on the folder whose menu was opened, and on it alone', () => {
	const asked = source.slice(source.indexOf('function askWhereItMoved('));
	const body = asked.slice(0, asked.indexOf('\n\t}'));
	expect(body).toMatch(/\{ from: relocateFrom, picked: relocatePicked \} = oneFolder\(root\)/);
	expect(body).not.toMatch(/relocatePicked = \[\]/);
});
