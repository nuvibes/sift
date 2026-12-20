/** What a wall or a cell says when it is set to everything and there is nothing: an admin has
 * added no files, a guest has been shared none. */
export function nothingYet(isAdmin: boolean): string {
	return isAdmin
		? 'Nothing here yet. Add some files and they will appear.'
		: 'Nothing has been shared with you yet.';
}
