<script lang="ts">
	/* NOT ON THE GALLERY: it draws nothing. */
	import { session } from '$lib/shell/session.svelte';
	import { vault } from '$lib/shell/vault.svelte';
	import { swapMode } from './mode.svelte';

	$effect(() => {
		if (session.viewer === undefined) return;
		swapMode.adopt(session.viewer?.id ?? null, session.isAdmin);
	});

	let wasUnlocked = false;
	$effect(() => {
		const unlocked = vault.unlocked;
		if (wasUnlocked && !unlocked && swapMode.on) swapMode.leave();
		wasUnlocked = unlocked;
	});
</script>
