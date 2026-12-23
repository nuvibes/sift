import { expect, it } from 'vitest';

import { COPY } from './Playback.search';

it('sends a search for a setting the player keeps to the player, by its name', () => {
	expect(COPY.onThePlayer('Volume')).toBe(
		'Set \u201cVolume\u201d on the player itself, which remembers what you last chose while watching.'
	);
});
