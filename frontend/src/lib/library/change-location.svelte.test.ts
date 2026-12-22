import { describe, expect, it } from 'vitest';
import {
	ChangeLocation,
	oneFolder,
	startsOf,
	type FolderCheck,
	type LocationCheck
} from './change-location.svelte';

function folder(rootId: string, verdict: FolderCheck['verdict']): FolderCheck {
	return {
		root_id: rootId,
		name: rootId,
		path: `\\\\nas\\Stash\\${rootId}`,
		new_path: `\\\\other\\Stash\\${rootId}`,
		state: 'done',
		folders_listed: 1,
		files_found: 1,
		known: 1,
		same: 1,
		missing: 0,
		other_size: 0,
		unknown: 0,
		sampled: 1,
		verdict,
		said: '',
		said_pieces: [],
		which: []
	};
}

function done(...folders: FolderCheck[]): LocationCheck {
	return { id: 'check', state: 'done', folders };
}

describe('Change location', () => {
	it("opens from one folder's menu on that folder's own place, and on that folder alone", () => {
		expect(oneFolder({ id: 'films', path: '\\\\nas\\Stash\\Films' })).toEqual({
			from: '\\\\nas\\Stash\\Films',
			picked: ['films']
		});
	});

	it('changes nothing until the check is done and none of the chosen folders is refused', () => {
		const moving = new ChangeLocation();
		moving.chosen = ['a', 'b'];
		expect(moving.ready).toBe(false);
		moving.check = { ...done(folder('a', 'go'), folder('b', 'go')), state: 'running' };
		expect(moving.ready).toBe(false);
		moving.check = done(folder('a', 'go'), folder('b', 'refused'));
		expect(moving.ready).toBe(false);
		moving.chosen = ['a'];
		expect(moving.ready).toBe(true);
	});

	it('asks before going on with files missing at the new place', () => {
		const moving = new ChangeLocation();
		moving.chosen = ['a'];
		moving.check = done(folder('a', 'some_missing'));
		expect(moving.someMissing).toBe(true);
		expect(moving.ready).toBe(false);
		moving.goOn = true;
		expect(moving.ready).toBe(true);
	});
});

describe('the places a library folder can be named by', () => {
	it('walks a drive path up to the drive', () => {
		expect(startsOf('D:\\media\\films\\')).toEqual(['D:\\media\\films', 'D:\\media', 'D:\\']);
	});

	it('stops a share path at the share, which is the smallest place it names', () => {
		expect(startsOf('\\\\nas\\Stash\\clips')).toEqual(['\\\\nas\\Stash\\clips', '\\\\nas\\Stash']);
	});

	it('walks a path on the computer running Sift up to the root', () => {
		expect(startsOf('/srv/media/films')).toEqual(['/srv/media/films', '/srv/media', '/srv', '/']);
	});

	it('offers nothing for no place at all', () => {
		expect(startsOf('')).toEqual([]);
	});
});
