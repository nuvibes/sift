export const ASKED_AGAIN_MS = 15_000;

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
