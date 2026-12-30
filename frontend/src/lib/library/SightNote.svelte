<script lang="ts">
	/* The one sentence that says whom a move shows files to, wherever a rule or a Move is drawn. */
	import Note from '$lib/components/common/Note.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { anybody, type IntoSight } from './into-sight';

	let { answer }: { answer: IntoSight } = $props();

	const guests = $derived(answer.guests);
	const who = $derived(
		guests.length > 2 ? `${counted(guests.length)} guests` : guests.join(' and ')
	);
	const them = $derived(guests.length === 1 ? who : 'those guests');
</script>

{#if anybody(answer)}
	<Note tone="caution">
		{#if who && answer.yours}
			Files in Hidden or restricted from {who} will show after they move, because the new folder isn't
			hidden or restricted.
		{:else if who && answer.someones}
			Files in a User's Hidden or restricted from {who} will show after they move, because the new folder
			isn't hidden or restricted.
		{:else if who}
			Files restricted from {who} will show for {them} after they move, because the new folder isn't restricted
			from {them}.
		{:else if answer.yours}
			Files in Hidden will show on Browse after they move, because the new folder isn't in Hidden.
		{:else}
			Files in a User's Hidden will show for that User after they move, because the new folder isn't
			in that User's Hidden.
		{/if}
	</Note>
{/if}
