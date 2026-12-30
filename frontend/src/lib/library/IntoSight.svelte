<script lang="ts">
	/* The sentence of a sheet that moves files, asked for the folders chosen in it. */
	import { anybody, intoSight, type IntoSight, type SightQuestion } from './into-sight';
	import SightNote from './SightNote.svelte';

	interface Props {
		/** What the sheet would do as it stands; null until its folders are chosen. */
		question: SightQuestion | null;
		/** Whether the answer is still on its way, for a press that waits for it. */
		asking?: boolean;
	}

	let { question, asking = $bindable(false) }: Props = $props();

	/* By its words, so a list read again under an open sheet is not another question. */
	const asked = $derived(question && JSON.stringify(question));
	let answer = $state.raw<IntoSight | null>(null);

	$effect(() => {
		answer = null;
		asking = asked !== null;
		if (asked === null) return;
		let current = true;
		void intoSight(JSON.parse(asked) as SightQuestion)
			.then((one) => {
				if (current) answer = one;
			})
			.catch(() => {
				// The press itself says why it can't be done.
			})
			.finally(() => {
				if (current) asking = false;
			});
		return () => (current = false);
	});
</script>

{#if answer && anybody(answer)}
	<div role="status"><SightNote {answer} /></div>
{/if}
