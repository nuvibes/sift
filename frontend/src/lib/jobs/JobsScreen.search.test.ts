import { describe, expect, it } from 'vitest';
import { COPY } from './JobsScreen.search';

/* The sentences of the Tasks page that count or name something. */
describe('the words of the Tasks page', () => {
	it('counts one task as one', () => {
		expect(COPY.all.runs(1)).toBe('Start the 1 task that has work to do.');
		expect(COPY.all.runs(4)).toBe('Start the 4 tasks that have work to do.');
	});

	it('says what Resume all does with nothing paused, and with some', () => {
		expect(COPY.all.resumes(0)).toBe('Allow paused tasks to start again.');
		expect(COPY.all.resumes(3)).toMatch(/^Resume .*3.* you paused\.$/);
	});

	it('names the task a press could not reach', () => {
		expect(COPY.cannotPause('Thumbnails')).toBe("Sift couldn't pause Thumbnails");
		expect(COPY.cannotCancel('Thumbnails')).toBe("Sift couldn't cancel Thumbnails");
		expect(COPY.list.failedOne('Thumbnails')).toBe('\u201cThumbnails\u201d');
	});

	it('names every folder a task waits for', () => {
		const said = COPY.waitsFor([{ text: 'Harbour' }, { text: 'Garden' }]);
		expect(said.map((piece) => piece.text).join('')).toBe(
			'Waiting to reconnect to Harbour and Garden.'
		);
	});
});
