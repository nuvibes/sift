import { expect, it } from 'vitest';

import { COPY } from './Playback.search';

it('sends a search for a setting the player keeps to the player, by its name', () => {
	expect(COPY.onThePlayer('Volume')).toBe(
		'Use \u201cVolume\u201d on the player to change this. Sift remembers what you chose last.'
	);
});
