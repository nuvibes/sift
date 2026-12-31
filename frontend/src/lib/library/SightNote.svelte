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
			Files that are hidden or restricted from {who} will be visible after they move, because the new
			folder isn't hidden or restricted.
		{:else if who && answer.someones}
			Files that another User hid or that are restricted from {who} will be visible after they move, because
			the new folder isn't hidden or restricted.
		{:else if who}
			Files restricted from {who} will show for {them} after they move, because the new folder isn't restricted
			from {them}.
		{:else if answer.yours}
			Your hidden files will be visible on Browse after they move, because the new folder isn't
			hidden.
		{:else}
			Files another User hid will be visible to them after they move, because they haven't hidden
			the new folder.
		{/if}
	</Note>
{/if}
