<script lang="ts">
	/* How many sign-ins were refused this week, and whether any had the right password. */
	/* LIVE: nothing moves it (read as the pane opens; no bell rings for a refused sign-in) */
	import { onMount } from 'svelte';
	import { Problem } from '$lib/components/common';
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

<!-- The total stands in the control column; where they came from and the warning under it. -->
{#snippet said()}
	{#if found}
		{#if found.outside > 0}<span>{FAILED.outside(found.outside)}</span>{/if}
		{#if found.password_right > 0}
			<span class="caution">{FAILED.passwordKnown(found.password_right)}</span>
		{/if}
	{/if}
{/snippet}

{#if loadFailed}
	<Problem message={FAILED.unread} />
{:else if found}
	<FactRow
		label={FAILED.name}
		help={found.last_at === null
			? FAILED.help
			: FAILED.last(sayAgo(found.last_at, Date.now() / 1000))}
		fact={FAILED.count(found.tries)}
		foot={found.outside > 0 || found.password_right > 0 ? said : undefined}
	/>
{/if}

<style>
	/* Read twice: somebody had the password. */
	.caution {
		color: var(--sift-warn);
	}
</style>
