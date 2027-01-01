import { heldFaces } from '$lib/components/swap/swap';
import { prime } from '$lib/entity/subject.svelte';
import { identifiedForPerson, recognitionOf } from '$lib/people/faces.svelte';
import { session } from '$lib/shell/session.svelte';

export function underCover(subject: () => string): { readonly ready: boolean } {
	let readFor = $state<string | null>(null);
	$effect(() => {
		const id = subject();
		const asked = session.isAdmin
			? Promise.allSettled([
					prime('identified', id, identifiedForPerson(id, { limit: 1, offset: 0 })),
					prime('recognition', id, recognitionOf(id)),
					prime('held', id, heldFaces(id))
				])
			: Promise.resolve();
		void asked.then(() => {
			if (id === subject()) readFor = id;
		});
	});
	return {
		get ready() {
			return readFor === subject();
		}
	};
}
