import { describe, expect, it } from 'vitest';
import {
	ChangeLocation,
	startOf,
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
		said: ''
	};
}

function done(...folders: FolderCheck[]): LocationCheck {
	return { id: 'check', state: 'done', folders };
}

describe('Change location', () => {
	it('offers the folder several library folders share, and the folder itself when alone', () => {
		const roots = ['\\\\nas\\Stash\\Films', '\\\\nas\\Stash\\Clips', 'D:\\Photos'];
		expect(startOf(roots[0], roots)).toBe('\\\\nas\\Stash');
		expect(startOf(roots[2], roots)).toBe('D:\\Photos');
		expect(startOf('/media/one', ['/media/one'])).toBe('/media/one');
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
