/* A file whose drive is away is asked for again while it is on screen: nothing rings when a drive
   comes back or a share wakes, so what said "can't reach" would say so until it was opened again. */

/** How often it is asked: one short question, which a drive still away answers no to. */
export const ASKED_AGAIN_MS = 15_000;

/** Call `ask` every so often while `away` holds and the page is looked at. Belongs to whatever
 * component calls it. */
export function whileOutOfReach(away: () => boolean, ask: () => void): void {
	const out = $derived(away());
	$effect(() => {
		if (!out) return;
		const asking = setInterval(() => {
			if (!document.hidden) ask();
		}, ASKED_AGAIN_MS);
		return () => clearInterval(asking);
	});
}
