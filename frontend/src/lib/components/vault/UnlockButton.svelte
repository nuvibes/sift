<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import { vault, vaultPrompt } from '$lib/shell/vault.svelte';

	function press() {
		if (vault.unlocked) {
			void vault.lock();
			return;
		}
		vaultPrompt.ask();
	}
</script>

<Button icon={vault.unlocked ? 'visibility' : 'lock'} onclick={press}>
	{vault.unlocked
		? 'Lock Hidden'
		: vault.loaded && !vault.pinSet
			? 'Create a PIN'
			: 'Unlock Hidden'}
</Button>

<style>
</style>
