import { goto } from '$app/navigation';
import type { Verb } from '$lib/components/common/verbs';
import { handedLoops } from './plays';
import { showing } from './wall.svelte';

const THEATER = 'theater';

export function handingLoops(
	verbs: readonly Verb[],
	loops: () => string[],
	done: () => void
): Verb[] {
	return verbs.map((verb) => {
		if (verb.id !== THEATER) return verb;
		const run = (): void => {
			const picked = loops();
			if (picked.length === 0) return;
			showing.hand(handedLoops(picked));
			done();
			void goto('/theater');
		};
		return { ...verb, run };
	});
}
