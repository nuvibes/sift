/* The origin of the page asking. On its own, with no import, since the process that fetches files
 * reads it too and holds none of the shell. */

/** The origin of a page, or null for an address with none of its own (`data:`, `about:`) or that
 *  cannot be read. What a page asks about is asked of this, never of an address it names. */
export function originOf(url: string): string | null {
	try {
		const origin = new URL(url).origin;
		return origin === 'null' ? null : origin;
	} catch {
		return null;
	}
}
