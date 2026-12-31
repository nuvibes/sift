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
					"Sift stops asking who this is. You can restore the group in Discarded groups. This doesn't change your files."
			}
		: {
				title: `Discard these ${counted(groups)} groups?`,
				consequence:
					"Sift stops asking who these are. You can restore the groups in Discarded groups. This doesn't change your files."
			};
}

/** Some faces of one group, discarded out of it. */
export function discardFacesAsks(faces: number): Question {
	return faces === 1
		? {
				title: 'Discard this face?',
				consequence:
					"This moves the face to its own group in Discarded groups, where you can restore it. This doesn't change your files."
			}
		: {
				title: `Discard these ${counted(faces)} faces?`,
				consequence:
					"This moves the faces to their own group in Discarded groups, where you can restore them. This doesn't change your files."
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
		? "This permanently deletes the face, and Sift won't find it again in that file. It doesn't delete the file."
		: "This permanently deletes the faces, and Sift won't find them again in those files. It doesn't delete the files.";
}

export function deleteGroupsAsks(groups: number, faces: number, looksLike?: string): Question {
	const what = faces === 1 ? 'the face' : `the ${counted(faces)} faces`;
	const where = groups === 1 ? theGroup(looksLike) : `these ${counted(groups)} groups`;
	return { title: `Delete ${what} in ${where}?`, consequence: deletingFacesDoes(faces) };
}
