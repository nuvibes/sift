<script lang="ts">
	import { anybody, intoSight, type IntoSight, type SightQuestion } from './into-sight';
	import SightNote from './SightNote.svelte';

	interface Props {
		question: SightQuestion | null;
		asking?: boolean;
	}

	let { question, asking = $bindable(false) }: Props = $props();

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
			.catch(() => {})
			.finally(() => {
				if (current) asking = false;
			});
		return () => (current = false);
	});
</script>

{#if answer && anybody(answer)}
	<div role="status"><SightNote {answer} /></div>
{/if}
