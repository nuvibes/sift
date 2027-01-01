export function nothingYet(isAdmin: boolean): string {
	return isAdmin
		? 'No files yet. Click Add to choose files or paste a link.'
		: 'Nobody has shared anything with you yet.';
}
