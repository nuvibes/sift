<script lang="ts">
	/* How many sign-ins were refused this week, and whether any had the right password. */
	/* LIVE: nothing moves it (read as the pane opens; no bell rings for a refused sign-in) */
	import { onMount } from 'svelte';
	import { Note, Problem } from '$lib/components/common';
	import { api } from '$lib/api/client';
	import type { FailedSignIns } from '$lib/api/door';
	import { sayAgo } from '$lib/shell/when';
	import FactRow from './FactRow.svelte';
	import { FAILED } from './Privacy.search';

	let found = $state<FailedSignIns | null>(null);
	let loadFailed = $state(false);

	onMount(async () => {
		try {
			found = await api.get<FailedSignIns>('/auth/failed');
		} catch {
			loadFailed = true;
		}
	});
</script>

{#if loadFailed}
	<Problem message={FAILED.unread} />
{:else if found}
	<FactRow
		label={FAILED.name}
		help={found.last_at === null
			? FAILED.help
			: FAILED.last(sayAgo(found.last_at, Date.now() / 1000))}
		fact={FAILED.count(found.tries, found.outside)}
	/>
	{#if found.password_right > 0}
		<Note tone="caution">{FAILED.passwordKnown(found.password_right)}</Note>
	{/if}
{/if}
