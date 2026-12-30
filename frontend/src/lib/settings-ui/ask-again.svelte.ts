/* What the server is still working out is told by nothing when it is known, so a screen that says
 * so asks for it. */

export const ASKED_AGAIN_MS = 2000;

/** Ask again every two seconds, one at a time, for as long as something is awaited. Called while a
 * component is set up; a failed ask is no answer, and the next one follows it. */
export function askAgainWhile(awaited: () => boolean, ask: () => Promise<unknown>): void {
	const waiting = $derived(awaited());
	$effect(() => {
		if (!waiting) return;
		let out = false;
		const again = setInterval(() => {
			if (out) return;
			out = true;
			void ask()
				.catch(() => undefined)
				.finally(() => (out = false));
		}, ASKED_AGAIN_MS);
		return () => clearInterval(again);
	});
}
