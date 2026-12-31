/** What a wall or a cell says when it is set to everything and there is nothing: an admin has
 * added no files, a guest has been shared none. */
export function nothingYet(isAdmin: boolean): string {
	return isAdmin
		? 'No files yet. Click Add to choose files or paste a link.'
		: 'Nobody has shared anything with you yet.';
}
