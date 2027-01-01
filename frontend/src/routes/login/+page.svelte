<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { needsSetup, session } from '$lib/shell/session.svelte';
	import AuthCard from './AuthCard.svelte';

	let checked = $state(false);

	$effect(() => {
		if (session.isSignedIn) void goto('/browse', { replace: true });
	});

	onMount(async () => {
		try {
			if (await needsSetup()) {
				await goto('/setup');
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
	<AuthCard mode="login" />
{/if}
