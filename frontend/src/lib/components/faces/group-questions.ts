/* What Discard and Delete ask before they act on face groups or on faces, worded for how many. */
import { counted } from '$lib/entity/entity-counts';

export interface Question {
	title: string;
	consequence: string;
}

/** One group as a question names it: by who it looks like, where a fingerprints file says. */
function theGroup(looksLike?: string): string {
	return looksLike ? `the group that looks like ${looksLike}` : 'this group';
}

export function discardGroupsAsks(groups: number, looksLike?: string): Question {
	return groups === 1
		? {
				title: `Discard ${theGroup(looksLike)}?`,
				consequence:
					'The group moves to Discarded, so Sift stops asking who it is. You can restore the group there, and no file is changed.'
			}
		: {
				title: `Discard these ${counted(groups)} groups?`,
				consequence:
					'The groups move to Discarded, so Sift stops asking who they are. You can restore the groups there, and no file is changed.'
			};
}

/** Some faces of one group, discarded out of it. */
export function discardFacesAsks(faces: number): Question {
	return faces === 1
		? {
				title: 'Discard this face?',
				consequence:
					'This face moves to Discarded as a new group, where you can restore the face. The rest of this group stays, and no file is changed.'
			}
		: {
				title: `Discard these ${counted(faces)} faces?`,
				consequence:
					'These faces move to Discarded as a new group, where you can restore the faces. The rest of this group stays, and no file is changed.'
			};
}

export function deleteFacesAsks(faces: number): Question {
	return {
		title: faces === 1 ? 'Delete this face?' : `Delete these ${counted(faces)} faces?`,
		consequence: deletingFacesDoes(faces)
	};
}

/** What deleting this many faces does, whichever screen asks. */
export function deletingFacesDoes(faces: number): string {
	return faces === 1
		? "This face is deleted permanently, and Sift won't find the face again in the file it came from. This can't be undone, and no file is deleted."
		: "These faces are deleted permanently, and Sift won't find these faces again in the files they came from. This can't be undone, and no file is deleted.";
}

export function deleteGroupsAsks(groups: number, faces: number, looksLike?: string): Question {
	const what = faces === 1 ? 'the face' : `the ${counted(faces)} faces`;
	const where = groups === 1 ? theGroup(looksLike) : `these ${counted(groups)} groups`;
	return { title: `Delete ${what} in ${where}?`, consequence: deletingFacesDoes(faces) };
}
