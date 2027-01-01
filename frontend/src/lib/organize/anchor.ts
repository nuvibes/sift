export function revealAnchored(id: string): boolean {
	if (!id) return false;
	const found = document.getElementById(id);
	if (!found) return false;
	if (typeof found.scrollIntoView === 'function') {
		found.scrollIntoView({ block: 'center' });
	}
	return true;
}
