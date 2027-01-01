import { counted } from '$lib/entity/entity-counts';

export function tagConfirmLabel(on: number, off = 0): string {
	if (on === 0 && off === 0) return 'Add Tags';
	if (off === 0) return on === 1 ? 'Add this Tag' : `Add these ${counted(on)} Tags`;
	if (on === 0) return off === 1 ? 'Remove tag' : `Remove these ${counted(off)} Tags`;
	return `Add ${on}, remove ${off}`;
}

export const PARTLY_APPLIED = 'Some of the selected files already have this';
