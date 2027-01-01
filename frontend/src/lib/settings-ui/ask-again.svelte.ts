const ASKED_AGAIN_MS = 2000;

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
