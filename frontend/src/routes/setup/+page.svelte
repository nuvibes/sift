<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { needsSetup } from '$lib/shell/session.svelte';
	import AuthCard from '../login/AuthCard.svelte';

	let checked = $state(false);

	onMount(async () => {
		try {
			if (!(await needsSetup())) {
				await goto('/login');
				return;
			}
		} catch {}
		checked = true;
	});
</script>

<svelte:head>
	<title>Sift</title>
</svelte:head>

{#if checked}
	<AuthCard mode="setup" />
{/if}
