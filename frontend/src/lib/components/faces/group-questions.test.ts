import { describe, expect, it } from 'vitest';

import { deleteGroupsAsks, deletingFacesDoes, discardGroupsAsks } from './group-questions';

describe('what Discard and Delete ask', () => {
	it('names one group for one and counts several, faces and groups apart', () => {
		expect(deleteGroupsAsks(1, 1).title).toBe('Delete the face in this group?');
		expect(deleteGroupsAsks(1, 1_200).title).toBe('Delete the 1,200 faces in this group?');
		expect(deleteGroupsAsks(3, 7).title).toBe('Delete the 7 faces in these 3 groups?');
		expect(deleteGroupsAsks(1, 7, 'Ada Lumen').title).toBe(
			'Delete the 7 faces in the group that looks like Ada Lumen?'
		);
		expect(discardGroupsAsks(1, 'Ada Lumen').title).toBe(
			'Discard the group that looks like Ada Lumen?'
		);
		expect(discardGroupsAsks(2).consequence).toContain('You can restore the groups there');
	});

	it('says which files the faces are not found in again', () => {
		expect(deletingFacesDoes(2)).toContain('these faces again in the files they came from');
		expect(deletingFacesDoes(1)).toContain('the face again in the file it came from');
	});
});
